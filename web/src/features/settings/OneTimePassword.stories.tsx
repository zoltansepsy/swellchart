import preview from '../../../.storybook/preview'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { OneTimePassword } from './OneTimePassword'

const meta = preview.meta({
  title: 'Settings/OneTimePassword',
  component: OneTimePassword,
  tags: ['autodocs'],
})

export const Default = meta.story({
  render: () => (
    <Dialog open>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>Invitation created</DialogTitle>
          <DialogDescription>
            Give them this password so they can sign in the first time.
          </DialogDescription>
        </DialogHeader>
        <OneTimePassword who="friend@example.com" password="kT7-pQ2x-Lm9v-Rw4z" onDone={() => {}} />
      </DialogContent>
    </Dialog>
  ),
})
