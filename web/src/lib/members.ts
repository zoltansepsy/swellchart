/** Members (admin): invite, reset sign-in, remove. Mirrors /admin/users in api/routes.py. */
import type { Me } from '@/features/auth/me'
import { api } from '@/lib/api'

export type Member = Me
export type MemberRole = 'admin' | 'trader'

export interface InviteRequest {
  email: string
  role: MemberRole
  display_name?: string | null
}

/** The temporary password is shown once; pass it on privately. */
export interface InviteResponse extends Member {
  temporary_password: string
}

export interface ResetResponse {
  temporary_password: string
}

export const listMembers = () => api<Member[]>('/admin/users')
export const inviteMember = (body: InviteRequest) =>
  api<InviteResponse>('/admin/users', { method: 'POST', body: JSON.stringify(body) })
export const resetSignIn = (userId: string) =>
  api<ResetResponse>(`/admin/users/${encodeURIComponent(userId)}/reset`, { method: 'POST' })
export const removeMember = (userId: string) =>
  api<void>(`/admin/users/${encodeURIComponent(userId)}`, { method: 'DELETE' })
