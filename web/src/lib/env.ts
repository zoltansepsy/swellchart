/**
 * Public build-time configuration. Vercel holds only these values (spec: Stack, Secrets):
 * the Supabase URL and its public anon key, plus the API's URL. Never put a secret here.
 */
export const env = {
  supabaseUrl: import.meta.env.VITE_SUPABASE_URL ?? 'http://127.0.0.1:54321',
  supabaseAnonKey: import.meta.env.VITE_SUPABASE_ANON_KEY ?? '',
  apiUrl: import.meta.env.VITE_API_URL ?? 'http://localhost:8000',
} as const
