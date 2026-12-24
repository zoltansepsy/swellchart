import { defineMain } from '@storybook/react-vite/node'

export default defineMain({
  stories: ['../src/**/*.mdx', '../src/**/*.stories.@(ts|tsx)'],
  addons: ['@storybook/addon-a11y', '@storybook/addon-docs'],
  framework: '@storybook/react-vite',
  // A CPU profile is only readable with source maps and whole function names (README, "Chart
  // performance").
  viteFinal: (config) =>
    process.env.CHART_PROFILE
      ? { ...config, build: { ...config.build, sourcemap: true, minify: false } }
      : config,
})
