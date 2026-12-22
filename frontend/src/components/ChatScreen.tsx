import { useEffect, useRef, useState } from 'react'
import { cartFromEvent, streamChat } from '../api'
import { MessageText } from '../lib/markdown'
import type { Cart, ChatMessage, PreviewStatus, User } from '../types'
import { CartDrawer } from './CartDrawer'
import { CartPanel } from './CartPanel'
import { OrderTracking } from './OrderTracking'
import { ResultCards } from './ResultCards'
import { ToolCallTrace } from './ToolCallTrace'
import { VoiceButton } from './VoiceButton'

const SUGGESTED_PROMPTS = [
  'What options do I have under \u20b9300?',
  'I want something spicy and vegetarian',
  'Order me a biryani for two',
  'Show me desserts nearby',
]

export function ChatScreen({ token, user, onLogout }: { token: string; user: User; onLogout: () => void }) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [cart, setCart] = useState<Cart | null>(null)
  const [preview, setPreview] = useState<PreviewStatus>({
    awaitingConfirmation: false,
    expiresAt: null,
    highValueAckNeeded: false,
  })
  const [drawerOpen, setDrawerOpen] = useState(false)
  const conversationId = useRef<string | undefined>(undefined)
  const lastUserText = useRef<string>('')
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  async function send(text: string) {
    if (!text.trim() || busy) return
    lastUserText.current = text
    setBusy(true)
    setMessages((m) => [...m, { role: 'user', text, toolCalls: [] }, { role: 'assistant', text: '', toolCalls: [] }])
    setInput('')
    try {
      for await (const ev of streamChat(token, { message: text, conversation_id: conversationId.current })) {
        setMessages((m) => {
          const next = [...m]
          const last = { ...next[next.length - 1] }
          if (ev.event === 'token') {
            last.text += (ev.data.text as string) ?? ''
          } else if (ev.event === 'tool_call_start') {
            last.toolCalls = [...last.toolCalls, { name: ev.data.name as string, args: ev.data.args as Record<string, unknown> }]
          } else if (ev.event === 'tool_call_end') {
            const calls = [...last.toolCalls]
            const idx = calls.map((c, i) => (c.result === undefined ? i : -1)).filter((i) => i >= 0).pop()
            if (idx !== undefined) calls[idx] = { ...calls[idx], result: ev.data.result as string }
            last.toolCalls = calls
          } else if (ev.event === 'error') {
            last.failed = true
          }
          next[next.length - 1] = last
          return next
        })
        if (ev.event === 'cart') setCart(cartFromEvent(ev.data))
        if (ev.event === 'done') {
          conversationId.current = ev.data.conversation_id as string
          setPreview({
            awaitingConfirmation: Boolean(ev.data.awaiting_confirmation),
            expiresAt: (ev.data.confirmation_expires_at as string) ?? null,
            highValueAckNeeded: Boolean(ev.data.high_value_ack_needed),
          })
        }
      }
    } catch {
      setMessages((m) => {
        const next = [...m]
        next[next.length - 1] = { ...next[next.length - 1], text: '', failed: true }
        return next
      })
    } finally {
      setBusy(false)
    }
  }

  const cartCount = cart?.items.reduce((n, it) => n + it.quantity, 0) ?? 0

  const ordersPanel = (
    <>
      <CartPanel
        cart={cart}
        busy={busy}
        preview={preview}
        onConfirm={() => send('Yes, place the order.')}
        onAdjust={send}
      />
      <OrderTracking token={token} />
    </>
  )

  return (
    <div className="flex min-h-screen flex-col bg-neutral-50">
      <header className="flex items-center justify-between border-b border-neutral-200 bg-white px-4 py-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-orange-600 text-base">
            &#127859;
          </span>
          <div>
            <h1 className="text-base font-bold tracking-tight text-neutral-900">twiggy.</h1>
            <p className="text-xs text-neutral-400">Powered by Genie AI</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden items-center gap-1 text-xs text-neutral-500 sm:flex">
            &#128205; {user.city}
          </span>
          <button onClick={onLogout} className="text-xs text-neutral-400 hover:text-neutral-600">
            Log out
          </button>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 p-4 md:flex-row">
        <div className="flex flex-1 flex-col rounded-xl border border-neutral-200 bg-white">
          <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && (
              <div className="space-y-3">
                <p className="text-sm text-neutral-400">Ask Genie for anything you're craving.</p>
                <div className="flex flex-wrap gap-2">
                  {SUGGESTED_PROMPTS.map((p) => (
                    <button
                      key={p}
                      onClick={() => send(p)}
                      className="rounded-full border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs text-neutral-600 hover:border-orange-300 hover:text-orange-600"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => {
              const isLast = i === messages.length - 1
              const loading = m.role === 'assistant' && busy && isLast && !m.text
              return (
                <div key={i} className={m.role === 'user' ? 'text-right' : 'text-left'}>
                  {loading ? (
                    <div className="inline-flex max-w-[85%] animate-pulse gap-1 rounded-xl bg-neutral-100 px-3 py-2.5">
                      <span className="h-2 w-2 rounded-full bg-neutral-300" />
                      <span className="h-2 w-2 rounded-full bg-neutral-300" />
                      <span className="h-2 w-2 rounded-full bg-neutral-300" />
                    </div>
                  ) : (
                    <div
                      className={
                        'inline-block max-w-[85%] rounded-xl px-3 py-2 text-sm text-left ' +
                        (m.role === 'user' ? 'bg-neutral-900 text-white' : 'bg-neutral-100 text-neutral-800')
                      }
                    >
                      {m.text && <MessageText text={m.text} />}
                      {m.failed && (
                        <span className="flex items-center gap-2 text-neutral-500">
                          Connection hiccup.
                          <button
                            onClick={() => send(lastUserText.current)}
                            className="font-medium text-orange-600 hover:underline"
                          >
                            Retry
                          </button>
                        </span>
                      )}
                    </div>
                  )}
                  {m.role === 'assistant' && (
                    <ResultCards calls={m.toolCalls} city={user.city} busy={busy} onAdd={send} />
                  )}
                  {m.role === 'assistant' && <ToolCallTrace calls={m.toolCalls} />}
                </div>
              )
            })}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              send(input)
            }}
            className="flex gap-2 border-t border-neutral-100 p-3"
          >
            <VoiceButton disabled={busy} onResult={(text) => setInput((v) => (v ? `${v} ${text}` : text))} />
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="What are you craving today?"
              disabled={busy}
              className="flex-1 rounded-full border border-neutral-300 px-4 py-2 text-sm outline-none focus:border-orange-500"
            />
            <button
              type="submit"
              disabled={busy}
              aria-label="Send"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-orange-600 text-white disabled:opacity-50"
            >
              &#10148;
            </button>
          </form>
        </div>

        <div className="hidden w-72 shrink-0 space-y-4 md:block">{ordersPanel}</div>
      </div>

      {cartCount > 0 && (
        <button
          onClick={() => setDrawerOpen(true)}
          className="fixed inset-x-4 bottom-4 z-10 flex items-center justify-between rounded-full bg-neutral-900 px-4 py-3 text-sm font-medium text-white shadow-lg md:hidden"
        >
          <span>
            View cart &middot; {cartCount} item{cartCount > 1 ? 's' : ''}
          </span>
          <span>Rs {cart?.total} &rsaquo;</span>
        </button>
      )}
      <CartDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)}>
        {ordersPanel}
      </CartDrawer>
    </div>
  )
}
