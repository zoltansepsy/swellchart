import type { ComponentProps } from 'react'

import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

type IconButtonProps = Omit<ComponentProps<typeof Button>, 'size'> & {
  /** The name, shown on hover and on keyboard focus; also the accessible name. */
  label: string
  /** The key that does the same, shown beside the name. */
  shortcut?: string
  /** Where the accessible name says more than the tooltip ("Notifications, 2 unread"). */
  'aria-label'?: string
  size?: ComponentProps<typeof Button>['size']
  side?: ComponentProps<typeof TooltipContent>['side']
}

/** A button with an icon and no word: its name appears beside it. Touch shows no tooltip. */
export function IconButton({
  label,
  shortcut,
  side = 'bottom',
  size = 'icon-sm',
  variant = 'ghost',
  'aria-label': ariaLabel = label,
  ...props
}: IconButtonProps) {
  return (
    <Tooltip>
      <TooltipTrigger
        asChild
        // Focus that a closing dialog hands back to a mouse user shows nothing.
        onFocus={(event) => {
          if (!event.currentTarget.matches(':focus-visible')) event.preventDefault()
        }}
      >
        <Button variant={variant} size={size} aria-label={ariaLabel} {...props} />
      </TooltipTrigger>
      <TooltipContent side={side}>{shortcut ? `${label}, ${shortcut}` : label}</TooltipContent>
    </Tooltip>
  )
}
