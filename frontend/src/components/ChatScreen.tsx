import { useRef, useState } from 'react'
import { cartFromEvent, streamChat } from '../api'
import { MessageText } from '../lib/markdown'
import type { Cart, ChatMessage, User } from '../types'
import { CartPanel } from './CartPanel'
import { OrderTracking } from './OrderTracking'
import { ResultCards } from './ResultCards'
import { ToolCallTrace } from './ToolCallTrace'
import { VoiceButton } from './VoiceButton'

export function ChatScreen({ token, user, onLogout }: { token: string; user: User; onLogout: () => void }) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [cart, setCart] = useState<Cart | null>(null)
  const [mobileTab, setMobileTab] = useState<'chat' | 'orders'>('chat')
  const conversationId = useRef<string | undefined>(undefined)

  async function send(text: string) {
    if (!text.trim() || busy) return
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
            last.text = (ev.data.message as string) ?? 'Something went wrong.'
          }
          next[next.length - 1] = last
          return next
        })
        if (ev.event === 'cart') setCart(cartFromEvent(ev.data))
        if (ev.event === 'done') conversationId.current = ev.data.conversation_id as string
      }
    } catch {
      setMessages((m) => {
        const next = [...m]
        next[next.length - 1] = { ...next[next.length - 1], text: '(connection error - try again)' }
        return next
      })
    } finally {
      setBusy(false)
    }
  }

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

      <div className="flex border-b border-neutral-200 bg-white md:hidden">
        {(['chat', 'orders'] as const).map((tab) => (
          <button
            key={tab}
            onClick={() => setMobileTab(tab)}
            className={
              'flex-1 border-b-2 py-2 text-sm font-medium ' +
              (mobileTab === tab ? 'border-orange-600 text-orange-600' : 'border-transparent text-neutral-400')
            }
          >
            {tab === 'chat' ? 'Chat' : `Cart${cart?.items.length ? ` (${cart.items.length})` : ''} & Orders`}
          </button>
        ))}
      </div>

      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 p-4 md:flex-row">
        <div
          className={
            'flex-1 flex-col rounded-xl border border-neutral-200 bg-white md:flex ' +
            (mobileTab === 'chat' ? 'flex' : 'hidden')
          }
        >
          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && (
              <p className="text-sm text-neutral-400">
                Say something like "I want paneer under 300 rupees in 30 minutes".
              </p>
            )}
            {messages.map((m, i) => (
              <div key={i} className={m.role === 'user' ? 'text-right' : 'text-left'}>
                <div
                  className={
                    'inline-block max-w-[85%] rounded-xl px-3 py-2 text-sm text-left ' +
                    (m.role === 'user' ? 'bg-neutral-900 text-white' : 'bg-neutral-100 text-neutral-800')
                  }
                >
                  {m.text ? (
                    <MessageText text={m.text} />
                  ) : m.role === 'assistant' && busy && i === messages.length - 1 ? (
                    '...'
                  ) : (
                    ''
                  )}
                </div>
                {m.role === 'assistant' && <ResultCards calls={m.toolCalls} city={user.city} />}
                {m.role === 'assistant' && <ToolCallTrace calls={m.toolCalls} />}
              </div>
            ))}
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

        <div className={'w-full shrink-0 space-y-4 md:block md:w-72 ' + (mobileTab === 'orders' ? 'block' : 'hidden')}>
          <CartPanel cart={cart} busy={busy} onConfirm={() => send('Yes, place the order.')} onAdjust={send} />
          <OrderTracking token={token} />
        </div>
      </div>
    </div>
  )
}
