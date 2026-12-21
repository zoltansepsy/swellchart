/** "UTC+01:00" for a zone right now ("GMT" is shown as "UTC"). */
export function zoneOffset(zone: string, at: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: zone,
      timeZoneName: 'longOffset',
    }).formatToParts(at)
    const name = parts.find((p) => p.type === 'timeZoneName')?.value ?? 'GMT'
    return name.replace('GMT', 'UTC')
  } catch {
    return ''
  }
}
