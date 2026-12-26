import preview from '../../.storybook/preview'

const GROUPS: Record<string, string[]> = {
  Surfaces: ['background', 'card', 'popover', 'muted', 'accent'],
  Text: ['foreground', 'muted-foreground', 'primary', 'destructive'],
  Market: ['bull', 'bear', 'invalidation', 'target', 'gap-cme', 'gap-fvg', 'warning'],
  'Wave counts': ['scenario-1', 'scenario-2', 'scenario-3', 'scenario-4', 'scenario-5'],
}

function Tokens() {
  return (
    <div className="flex flex-col gap-6">
      {Object.entries(GROUPS).map(([group, names]) => (
        <section key={group} className="flex flex-col gap-2">
          <h2 className="text-sm font-medium">{group}</h2>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
            {names.map((name) => (
              <div key={name} className="flex flex-col gap-1">
                <div className="h-10 rounded-md border" style={{ background: `var(--${name})` }} />
                <span className="price text-xs" style={{ color: `var(--${name})` }}>
                  {name}
                </span>
              </div>
            ))}
          </div>
        </section>
      ))}
      <section className="flex flex-col gap-1">
        <h2 className="text-sm font-medium">Type scale</h2>
        <p className="text-xs">12 px · Labels and tags</p>
        <p className="text-sm">14 px · Body and tables</p>
        <p className="text-base">16 px · Emphasis</p>
        <p className="text-lg">20 px · Section titles</p>
        <p className="text-xl">28 px · Headline numbers</p>
        <p className="price text-base">BTC 104,250.50 · −2.31%</p>
      </section>
    </div>
  )
}

const meta = preview.meta({ title: 'Design/Tokens', component: Tokens })

export const All = meta.story({})
