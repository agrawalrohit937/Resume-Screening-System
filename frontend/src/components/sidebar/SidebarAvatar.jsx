import { useEffect, useState } from 'react'
import { resolveAvatarUrl, getInitials } from '../../utils/avatarUtils'

export default function SidebarAvatar({ user, isPremium, isPro }) {
  const [imgError, setImgError] = useState(false)
  const avatarUrl = resolveAvatarUrl(user)

  useEffect(() => {
    setImgError(false)
  }, [avatarUrl])

  const initials = getInitials(user?.full_name)

  return (
    <div className="w-10 h-10 rounded-full overflow-hidden shrink-0 flex items-center justify-center bg-slate-100 border border-slate-200/80 shadow-2xs">
      {avatarUrl && !imgError ? (
        <img
          src={avatarUrl}
          alt={user?.full_name || 'User'}
          referrerPolicy="no-referrer"
          className="w-full h-full object-cover rounded-full"
          onError={() => setImgError(true)}
        />
      ) : (
        <div
          className={`w-full h-full flex items-center justify-center text-white font-black text-xs ${
            isPremium
              ? 'bg-gradient-to-br from-[#F3C24B] to-[#B9812A]'
              : isPro
              ? 'bg-gradient-to-br from-slate-500 to-slate-700'
              : 'bg-gradient-to-br from-[#38AEEA] to-[#1d6fa5]'
          }`}
        >
          {initials}
        </div>
      )}
    </div>
  )
}
