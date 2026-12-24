export interface LoadResult {
  score: number
  fcp: number
  lcp: number
  tbt: number
  cls: number
  /** Transferred script bytes, in kB. */
  scripts: number
  url: string
}

export const LIGHTHOUSE: string
export const THROTTLING: string
export const ACCEPT_OWN_CERTIFICATE: string
export function lighthouse(url: string, port: number, extra?: string[]): Promise<LoadResult>
export function summary(results: LoadResult[]): string
