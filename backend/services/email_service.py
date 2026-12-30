"""
Brevo HTTP API Email Service — sends transactional emails via Brevo REST API v3
(https://api.brevo.com/v3/smtp/email) using HTTPS over port 443.
"""

import asyncio
import base64
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
import jinja2
import structlog

from core.config import settings
from schemas.otp_schema import OTPPurpose

logger = structlog.get_logger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "email"

_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=True,
)

_OTP_DISPATCH = {
    OTPPurpose.SIGNUP_VERIFICATION: ("otp_verification.html", "Verify your CareerShala email"),
    OTPPurpose.PASSWORD_RESET: ("password_reset.html", "Reset your CareerShala password"),
}

def _render_template(filename: str, **context) -> str:
    public_base = (settings.FRONTEND_URL or "https://www.careershala.tech").rstrip("/")
    context.setdefault("base_url", public_base)
    context.setdefault("logo_url", f"{public_base}/logo_email.png")
    context.setdefault("support_email", settings.SUPPORT_EMAIL or "support@careershala.tech")
    context.setdefault("careers_email", settings.CAREERS_EMAIL or "careers@careershala.tech")
    context.setdefault("year", str(datetime.now().year))

    return _jinja_env.get_template(filename).render(**context)


class EmailService:
    """Production-ready Brevo HTTP API Mailer Service."""

    async def _send_brevo_email(
        self,
        *,
        to_email: str,
        to_name: Optional[str] = None,
        subject: str,
        html_body: str,
        text_body: Optional[str] = None,
        reply_to_email: Optional[str] = None,
        reply_to_name: Optional[str] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
        sender_email: Optional[str] = None,
        sender_name: Optional[str] = None,
        is_critical: bool = False,
        max_retries: int = 1,
    ) -> Dict[str, Any]:
        """Core async method for dispatching emails via Brevo HTTP API (v3/smtp/email).
        
        Critical emails (OTP, Auth, Password Reset, Team Invites) use automatic retry backoff.
        Non-critical emails (Job Alerts, Newsletters) fail fast with structured warning logs.
        """
        api_key = settings.BREVO_API_KEY
        if not api_key:
            logger.error("Brevo API Key Missing", to=to_email, subject=subject)
            return {"sent": False, "error": "BREVO_API_KEY is not configured"}

        default_sender = settings.mail_sender
        payload: Dict[str, Any] = {
            "sender": {
                "name": sender_name or default_sender["name"],
                "email": sender_email or default_sender["email"],
            },
            "to": [{"email": to_email, **({"name": to_name} if to_name else {})}],
            "subject": subject,
            "htmlContent": html_body,
        }
        if text_body:
            payload["textContent"] = text_body
        if reply_to_email:
            payload["replyTo"] = {"email": reply_to_email, **({"name": reply_to_name} if reply_to_name else {})}
        if attachments:
            payload["attachment"] = attachments

        headers = {
            "accept": "application/json",
            "api-key": api_key,
            "content-type": "application/json",
        }
        logger.info("Sending Email via Brevo HTTP API", to=to_email, subject=subject, is_critical=is_critical)

        effective_retries = max(max_retries, 3 if is_critical else 1)

        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
            for attempt in range(1, effective_retries + 1):
                try:
                    response = await client.post(BREVO_API_URL, headers=headers, json=payload)

                    if response.status_code in (200, 201, 202):
                        message_id = response.json().get("messageId") or "brevo-success"
                        logger.info("Brevo Email Sent", to=to_email, message_id=message_id, attempt=attempt)
                        return {"sent": True, "to": to_email, "subject": subject, "message_id": message_id}

                    if response.status_code in (429, 500, 502, 503, 504) and attempt < effective_retries:
                        retry_after = response.headers.get("Retry-After") if response.status_code == 429 else None
                        delay = min(float(retry_after), 10.0) if (retry_after and retry_after.replace(".", "", 1).isdigit()) else min(attempt * 1.7, 10.0)
                        logger.warning("Brevo transient error, retrying", status=response.status_code, attempt=attempt, delay=delay)
                        await asyncio.sleep(delay)
                        continue

                    logger.error("Brevo API Error", status_code=response.status_code, to=to_email, response_text=response.text[:300])
                    return {"sent": False, "uncertain": False, "error": f"Brevo API returned status {response.status_code}", "detail": response.text}

                except httpx.ReadTimeout as exc:
                    # Payload was already transmitted; do NOT retry to avoid duplicate emails.
                    logger.warning("Brevo ReadTimeout (uncertain outcome)", to=to_email, error=str(exc))
                    return {"sent": False, "uncertain": True, "error": f"Brevo ReadTimeout after dispatch (uncertain provider status): {exc}"}

                except httpx.RequestError as exc:
                    if attempt < effective_retries:
                        await asyncio.sleep(min(attempt * 1.5, 6.0))
                        continue
                    logger.error("Brevo API Connection Failed", to=to_email, error=str(exc))
                    return {"sent": False, "uncertain": False, "error": f"Brevo HTTP API error: {exc}"}

                except Exception as exc:
                    logger.exception("Unexpected Brevo Dispatch Error", to=to_email, error=str(exc))
                    return {"sent": False, "uncertain": False, "error": "Unexpected error while dispatching email via Brevo."}

    async def _send(self, to_email: str, subject: str, html_body: str, is_critical: bool = False) -> bool:
        result = await self._send_brevo_email(to_email=to_email, subject=subject, html_body=html_body, is_critical=is_critical)
        return bool(result.get("sent"))

    async def send_otp(self, to_email: str, full_name: str, otp: str, purpose: OTPPurpose) -> bool:
        """1. User Sign-up / Auth OTP Verification (Critical delivery with 3x retry)"""
        template, subject = _OTP_DISPATCH[purpose]

        html = _render_template(
            template,
            full_name=full_name or "there",
            otp=otp,
            expiry_minutes=settings.OTP_EXPIRE_MINUTES,
        )
        return await self._send(to_email, subject, html, is_critical=True)

    async def send_team_invitation(
        self,
        *,
        recipient_email: str,
        inviter_name: str,
        organization_name: str,
        role: str,
        invite_url: str,
        expires_days: int = 7,
    ) -> bool:
        """Sends an enterprise team invitation email via Brevo HTTP API with an acceptance CTA button."""
        role_label_map = {
            "recruiter": "HR Recruiter",
            "interviewer": "Technical Interviewer",
            "executive": "Executive Owner",
        }
        role_name = role_label_map.get(role.lower(), role.title().replace("_", " "))
        subject = f"You're invited to join {organization_name} on CareerShala as {role_name}"

        html = _render_template(
            "team_invitation.html",
            recipient_email=recipient_email,
            inviter_name=inviter_name or "An organization administrator",
            organization_name=organization_name or "CareerShala Enterprise",
            role_name=role_name,
            invite_url=invite_url,
            expiry_days=expires_days,
        )
        return await self._send(recipient_email, subject, html, is_critical=True)

    async def send_live_interview_invitation(
        self,
        *,
        recipient_email: str,
        candidate_name: str = "Candidate",
        company_name: str = "Hiring Team",
        job_title: str = "Open Position",
        interview_mode_label: str = "Live AI Assessment",
        magic_link_url: str = "",
        expiry_hours: int = 48,
        company_logo: Optional[str] = None,
    ) -> bool:
        """Sends an enterprise B2B Live AI interview magic link invitation email."""
        if not recipient_email:
            logger.warning("No recipient email provided for live interview invitation")
            return False

        subject = f"Interview Invitation: {job_title} - {company_name}"

        html = _render_template(
            "live_interview_invitation.html",
            candidate_name=candidate_name,
            company_name=company_name,
            job_title=job_title,
            interview_mode_label=interview_mode_label,
            magic_link_url=magic_link_url,
            expiry_hours=expiry_hours,
            company_logo=company_logo,
        )
        logger.info("Dispatching live interview invitation email", to=recipient_email, job=job_title)
        return await self._send(recipient_email, subject, html, is_critical=True)

    async def send_candidate_hired(
        self,
        *,
        to_email: str,
        candidate_name: str,
        job_title: str,
        company_name: str,
        recruiter_email: Optional[str] = None,
        salary_range: Optional[str] = None,
        location: Optional[str] = None,
        company_logo: Optional[str] = None,
    ) -> bool:
        """Sends an official congratulations / job offer notification email to the hired candidate."""
        if not to_email:
            logger.warning("No recipient email provided for candidate hired email")
            return False

        subject = f"Offer of Employment: {job_title} - {company_name}"

        html = _render_template(
            "candidate_hired.html",
            candidate_name=candidate_name,
            company_name=company_name,
            job_title=job_title,
            recruiter_email=recruiter_email,
            salary_range=salary_range,
            location=location or "Remote",
            company_logo=company_logo,
        )
        logger.info("Dispatching candidate hired offer email", to=to_email, company=company_name, job=job_title)
        return await self._send(to_email, subject, html, is_critical=True)

    async def send_certificate(
        self,
        *,
        recipient_email: str,
        recipient_name: str,
        topic: str,
        score: float,
        grade_label: str,
        difficulty: str,
        cert_id: str,
        issued_at: Any,
        public_url: str,
        pdf_bytes: bytes,
        is_update: bool = False,
    ) -> bool:
        """2. Certificate Delivery with PDF attachment"""
        verification_url = f"{settings.cert_verify_base_url}/{cert_id}"
        issued_str = issued_at.strftime("%d %B %Y") if hasattr(issued_at, "strftime") else str(issued_at)
        if is_update:
            subject = f"✨ Updated CareerShala Certificate: {topic} ({grade_label} • {int(score)}%)"
        else:
            subject = f"🎉 Congratulations {recipient_name}! Your CareerShala Certificate is Ready"

        linkedin_params = urlencode({
            "startTask": "CERTIFICATION_NAME",
            "name": f"CareerShala {topic} Certificate",
            "organizationName": "CareerShala",
            "issueYear": issued_at.year if hasattr(issued_at, "year") else datetime.now().year,
            "issueMonth": issued_at.month if hasattr(issued_at, "month") else datetime.now().month,
            "certId": str(cert_id),
            "certUrl": public_url or verification_url,
        })
        linkedin_url = f"https://www.linkedin.com/profile/add?{linkedin_params}"

        html_body = _render_template(
            "certificate_delivery.html",
            recipient_name=recipient_name,
            topic=topic,
            difficulty=difficulty,
            score=score,
            grade_label=grade_label,
            issued_str=issued_str,
            cert_id=cert_id,
            public_url=public_url,
            linkedin_url=linkedin_url,
            verification_url=verification_url,
            is_update=is_update,
        )

        pdf_b64 = base64.b64encode(pdf_bytes).decode("utf-8")
        filename = f"CareerShala_Certificate_{topic.replace(' ', '_')}.pdf"

        result = await self._send_brevo_email(
            to_email=recipient_email,
            to_name=recipient_name,
            subject=subject,
            html_body=html_body,
            attachments=[{"name": filename, "content": pdf_b64}],
        )
        return bool(result.get("sent"))

    async def send_career_application(
        self,
        *,
        applicant_name: str,
        applicant_email: str,
        role_title: str,
        portfolio_url: Optional[str] = None,
        cover_letter: Optional[str] = None,
        resume_bytes: Optional[bytes] = None,
        resume_filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send job application notification email to hiring team via Brevo HTTP API with attached resume PDF."""
        careers_email = settings.CAREERS_EMAIL or "careers@careershala.tech"
        subject = f"💼 New Job Application: {applicant_name} — {role_title}"

        name_parts = [p for p in applicant_name.strip().split() if p]
        applicant_initials = (name_parts[0][0] + (name_parts[-1][0] if len(name_parts) > 1 else "")) if name_parts else "CS"

        html_body = _render_template(
            "career_application.html",
            applicant_name=applicant_name,
            applicant_initials=applicant_initials.upper(),
            role_title=role_title,
            applicant_email=applicant_email,
            portfolio_url=(portfolio_url or "").strip(),
            cover_letter=(cover_letter or "").strip(),
            has_resume=bool(resume_bytes and resume_filename),
            resume_filename=resume_filename or "",
            applied_date=datetime.now(timezone.utc).strftime("%B %d, %Y • %H:%M UTC"),
        )

        attachments_payload = []
        if resume_bytes and resume_filename:
            b64_content = base64.b64encode(resume_bytes).decode("utf-8")
            attachments_payload.append({
                "name": resume_filename,
                "content": b64_content,
            })

        return await self._send_brevo_email(
            to_email=careers_email,
            to_name="CareerShala Hiring Team",
            subject=subject,
            html_body=html_body,
            reply_to_email=applicant_email,
            reply_to_name=applicant_name,
            attachments=attachments_payload if attachments_payload else None,
        )


async def _load_attachments(file_paths: List[str]) -> List[tuple[str, bytes]]:
    """Reads attachment bytes from HTTP(S) URLs or local file paths."""
    loaded: List[tuple[str, bytes]] = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        for file_path in file_paths:
            if not file_path:
                continue
            try:
                if file_path.startswith(("http://", "https://")):
                    resp = await client.get(file_path)
                    resp.raise_for_status()
                    url_name = Path(file_path.split("?")[0]).name
                    filename = url_name if (url_name and "." in url_name) else "resume.pdf"
                    loaded.append((filename, resp.content))
                else:
                    p = Path(file_path)
                    if p.exists():
                        loaded.append((p.name, p.read_bytes()))
                    else:
                        logger.warning("Attachment file path missing", file_path=file_path)
            except Exception as exc:
                logger.error("Error loading attachment", file_path=file_path, error=str(exc))
    return loaded


async def send_with_attachments(
    *,
    to: str,
    subject: str,
    html_body: str,
    attachments: List[str],
    reply_to_email: Optional[str] = None,
    reply_to_name: Optional[str] = None,
) -> str:
    """Sends an email with file attachments via Brevo HTTP API."""
    loaded = await _load_attachments(attachments)
    brevo_attachments = [
        {"name": name, "content": base64.b64encode(data).decode("utf-8")}
        for name, data in loaded
    ]
    svc = EmailService()
    res = await svc._send_brevo_email(
        to_email=to,
        subject=subject,
        html_body=html_body,
        reply_to_email=reply_to_email or settings.mail_sender["email"],
        reply_to_name=reply_to_name or settings.mail_sender["name"],
        attachments=brevo_attachments or None,
    )
    if res.get("sent"):
        return res["message_id"]
    raise Exception(res.get("error") or "Failed to send email via Brevo HTTP API")


async def send_application_via_gmail_api(
    *,
    to: str,
    subject: str,
    html_body: str,
    attachments: List[str],
    user_id: str,
    user_repo,
) -> str:
    """Sends an application via Google Gmail API if user connected Gmail OAuth, else falls back to Brevo."""
    from googleapiclient.discovery import build
    from services.gmail_token_service import GmailTokenService

    try:
        token_service = GmailTokenService(user_repo)
        creds = await token_service.get_valid_credentials(user_id)
        if creds:
            service = build("gmail", "v1", credentials=creds)
            from email.message import EmailMessage

            msg = EmailMessage()
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content("This email requires an HTML-capable email client to view.")
            msg.add_alternative(html_body, subtype="html")

            for filename, content in await _load_attachments(attachments):
                msg.add_attachment(content, maintype="application", subtype="pdf", filename=filename)

            raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            sent_message = service.users().messages().send(userId="me", body={"raw": raw_message}).execute()
            msg_id = sent_message.get("id", "")
            logger.info("Application email sent via Gmail API", to=to, message_id=msg_id)
            return msg_id
    except Exception as err:
        logger.warning(f"Gmail API dispatch failed or not connected for user {user_id}: {err}. Falling back to Brevo HTTP service.")

    user_doc = await user_repo.get_by_id(user_id)
    return await send_with_attachments(
        to=to,
        subject=subject,
        html_body=html_body,
        attachments=attachments,
        reply_to_email=user_doc.email if user_doc else None,
        reply_to_name=user_doc.full_name if user_doc else None,
    )


# ══════════════════════════════════════════════════════════════════════════════
# NIGHTLY AI JOB ALERT EMAIL SERVICE (BREVO HTTP API)
# ══════════════════════════════════════════════════════════════════════════════

async def send_job_alert_email(
    to_email: str,
    candidate_name: str,
    matched_jobs: List[Dict[str, Any]],
    has_resume: bool = True,
) -> Dict[str, Any]:
    """Sends a personalized Job Alert email via Brevo HTTP API v3."""
    if not to_email or not matched_jobs:
        return {"sent": False, "error": "Recipient email and matched jobs are required"}

    frontend_url = (settings.FRONTEND_URL or "https://www.careershala.tech").rstrip("/")
    first_name = (candidate_name or "").strip().split()[0].title() if (candidate_name or "").strip() else "there"
    count = len(matched_jobs)
    role_word = "roles" if count != 1 else "role"

    subject = (
        f"Handpicked {count} {role_word} matching your profile, {first_name}"
        if has_resume
        else f"Thought you might like these {count} open {role_word}, {first_name}"
    )
    hero_title = f"{count} handpicked opportunities matching your profile"
    intro_message = (
        f"I reviewed open positions across our hiring partners and shortlisted "
        f"<strong>{count} {role_word}</strong> worth exploring:"
    )

    job_cards = []
    text_lines = [
        f"Hi {first_name},",
        "",
        f"I reviewed open positions across our network and shortlisted {count} {role_word} for you:\n",
    ]

    for job in matched_jobs:
        title = str(job.get("title") or "Software Engineer")
        company = str(job.get("company_name") or job.get("company") or "CareerShala Partner")
        loc = str(job.get("location") or "Remote").strip()
        mode = str(job.get("work_mode") or job.get("job_type") or "").strip()
        salary = str(job.get("salary_range") or job.get("salary") or "") or None
        job_id = str(job.get("id") or "")
        job_url = f"{frontend_url}/jobs?jobId={job_id}" if job_id else f"{frontend_url}/jobs"

        raw_logo = str(job.get("company_logo_url") or job.get("logo_url") or "").strip()
        logo_url = raw_logo if raw_logo.startswith(("http://", "https://")) else None

        badges = [loc] if loc else []
        if mode and mode.lower() != loc.lower():
            badges.append(mode)

        skills = [str(s) for s in (job.get("matched_skills") or job.get("required_skills") or [])[:4]]
        job_cards.append({
            "title": title,
            "company": company,
            "initial": company[:1].upper() or "C",
            "logo_url": logo_url,
            "job_url": job_url,
            "badges": badges,
            "salary": salary,
            "skills": skills,
        })

        text_lines.append(f"- {title} at {company}")
        text_lines.append(f"  Location: {loc} ({mode})" if mode else f"  Location: {loc}")
        if salary:
            text_lines.append(f"  Salary: {salary}")
        text_lines.append(f"  View & Apply: {job_url}\n")

    text_lines.append(f"Browse all active openings: {frontend_url}/jobs\n")
    text_lines.append("Best regards,\nRohit Agrawal\nCareerShala")

    html_template = _render_template(
        "job_alert.html",
        subject=subject,
        hero_title=hero_title,
        intro_message=intro_message,
        first_name=first_name,
        job_cards=job_cards,
        base_url=frontend_url,
    )

    reply_email = settings.SUPPORT_EMAIL or "support@careershala.tech"
    brevo_res = await EmailService()._send_brevo_email(
        to_email=to_email,
        to_name=candidate_name,
        subject=subject,
        html_body=html_template,
        text_body="\n".join(text_lines),
        sender_name="Rohit from CareerShala",
        sender_email=settings.MAIL_FROM_EMAIL or reply_email,
        reply_to_email=reply_email,
        reply_to_name="Rohit from CareerShala",
    )
    if brevo_res.get("sent"):
        logger.info("Job alert email dispatched via Brevo", to=to_email, count=count, message_id=brevo_res.get("message_id"))
        return {
            "sent": True,
            "method": "brevo",
            "to": to_email,
            "count": count,
            "message_id": brevo_res.get("message_id"),
        }

    logger.warning("Brevo returned error for job alert", res=brevo_res)
    return {
        "sent": False,
        "uncertain": brevo_res.get("uncertain", False),
        "error": brevo_res.get("error", "Failed to dispatch email via Brevo"),
        "to": to_email,
        "count": count,
    }


