import { Send } from 'lucide-react'

/** A placeholder: #26 replaces this file with the real chat linking. */
export function TelegramSection() {
  return (
    <section className="flex flex-col gap-3 rounded-lg border bg-card p-4">
      <div className="flex items-center gap-3">
        <Send className="size-5 text-muted-foreground" aria-hidden />
        <div className="flex flex-col">
          <span className="text-sm font-medium">Telegram</span>
          <span className="text-xs text-muted-foreground">Not linked</span>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        Swellchart sends every alert through one Telegram bot, to your own chat. Linking arrives
        with M6: you will get a one-time code here and send /start &lt;code&gt; to the bot. Until
        then no alerts are sent.
      </p>
    </section>
  )
}
