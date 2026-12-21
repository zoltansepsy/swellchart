/** Registers the service worker in production builds only (never in dev, where it would cache). */
export function registerServiceWorker(
  nav: Pick<Navigator, 'serviceWorker'> = navigator,
  prod: boolean = import.meta.env.PROD,
) {
  if (!prod || !('serviceWorker' in nav)) return
  window.addEventListener('load', () => {
    nav.serviceWorker
      .register('/sw.js', { scope: '/', updateViaCache: 'none' })
      .catch((error: unknown) => console.warn('Service worker registration failed', error))
  })
}
