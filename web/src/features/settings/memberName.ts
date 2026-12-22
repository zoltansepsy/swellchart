import type { Member } from '@/lib/members'

export const memberName = (m: Member) => m.display_name ?? m.email ?? 'this member'
