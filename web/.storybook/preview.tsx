import addonA11y from '@storybook/addon-a11y'
import addonDocs from '@storybook/addon-docs'
import { definePreview } from '@storybook/react-vite'
import { MotionConfig } from 'motion/react'
import { useEffect } from 'react'

import '../src/index.css'
import { TooltipProvider } from '../src/components/ui/tooltip'
import { applyAppearance, type Palette, type Theme } from '../src/stores/ui'

/**
 * Every story renders with the app's tokens. The toolbar switches theme and palette, so each
 * component can be checked in both themes (spec: UX quality bar).
 */
export default definePreview({
  addons: [addonA11y(), addonDocs()],
  globalTypes: {
    theme: {
      description: 'Colour theme',
      toolbar: { icon: 'mirror', items: ['dark', 'light'], dynamicTitle: true },
    },
    palette: {
      description: 'Bull and bear colours',
      toolbar: { icon: 'eye', items: ['standard', 'colorblind'], dynamicTitle: true },
    },
  },
  initialGlobals: { theme: 'dark', palette: 'standard' },
  decorators: [
    (Story, { globals, parameters }) => {
      const theme = globals.theme as Theme
      const palette = globals.palette as Palette
      useEffect(() => applyAppearance(theme, palette), [theme, palette])
      // Fullscreen stories (the app shell) fill the viewport themselves.
      const padding = parameters.layout === 'fullscreen' ? '' : 'p-4'
      return (
        <MotionConfig reducedMotion="user">
          <TooltipProvider delayDuration={300} skipDelayDuration={200}>
            <div className={`bg-background text-foreground ${padding}`}>
              <Story />
            </div>
          </TooltipProvider>
        </MotionConfig>
      )
    },
  ],
  parameters: {
    // Fail the a11y panel on violations, including WCAG AA colour contrast.
    a11y: { test: 'error' },
    controls: { matchers: { color: /(background|color)$/i, date: /Date$/i } },
  },
})
