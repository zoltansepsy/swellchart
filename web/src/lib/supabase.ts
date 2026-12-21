import { createClient } from '@supabase/supabase-js'

import { env } from '@/lib/env'

/** Sign-in and Realtime only. All data is read through the API. */
export const supabase = createClient(env.supabaseUrl, env.supabaseAnonKey || 'missing-anon-key', {
  auth: { persistSession: true, autoRefreshToken: true },
})
