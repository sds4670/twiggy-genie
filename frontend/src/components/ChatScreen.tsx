import { useEffect, useRef, useState } from 'react'
import { ApiError, cartFromEvent, createGroupOrder, getCart, getPreferences, streamChat } from '../api'
import { speak, speechSynthesisSupported, stopSpeaking, type GenieLanguage } from '../lib/speak'
import { loadVoicePrefs, saveVoicePrefs, type LanguagePref } from '../lib/voicePrefs'
import { MessageText } from '../lib/markdown'
import type { Cart, ChatMessage, OrderStatus, Preferences, PreviewStatus, User } from '../types'
import { CartDrawer } from './CartDrawer'
import { CartPanel } from './CartPanel'
import { DiscoverPanel } from './DiscoverPanel'
import { OrderHistory } from './OrderHistory'
import { OrderTracking } from './OrderTracking'
import { ProfileEditor } from './ProfileEditor'
import { ResultCards } from './ResultCards'
import { ToolCallTrace } from './ToolCallTrace'
import { VoiceButton } from './VoiceButton'

const LANGUAGE_OPTIONS: { value: LanguagePref; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'en', label: 'English' },
  { value: 'hi', label: 'Hindi' },
  { value: 'hinglish', label: 'Hinglish' },
]

// Category shortcuts straight from the real dataset's cuisines (services/search.py's
// `cuisine` filter), plus the two most common constraint-only asks -- never an
// invented category the catalog doesn't actually have.
const CATEGORY_SHORTCUTS = [
  { label: 'Biryani', prompt: 'Show me biryani' },
  { label: 'South Indian', prompt: 'Show me South Indian food' },
  { label: 'Chinese', prompt: 'Show me Chinese food' },
  { label: 'North Indian', prompt: 'Show me North Indian food' },
  { label: 'Street food', prompt: 'Show me street food' },
  { label: 'Desserts', prompt: 'Show me desserts' },
  { label: 'Under \u20b9300', prompt: 'Show me food under \u20b9300' },
  { label: 'Quick delivery', prompt: 'Show me something that delivers quickly' },
]

// Tool calls that mutate server state -- if one of these actually completed
// before a connection dropped, blindly resending the same text could repeat
// the mutation (e.g. add the dish twice). place_order/cancel_order are
// already idempotent server-side (a reused confirmation id is rejected, a
// cancelled order can't be cancelled again), but add_to_cart is not, so a
// turn that reached one of these tools needs a reconcile-first retry.
const MUTATING_TOOLS = new Set(['add_to_cart', 'place_order', 'cancel_order'])

let nextMessageId = 0
function genMessageId(): string {
  nextMessageId += 1
  return `m${Date.now()}-${nextMessageId}`
}

const STATUS_LABELS: Record<string, string> = {
  PLACED: 'placed',
  ACCEPTED: 'accepted by the restaurant',
  PREPARING: 'being prepared',
  OUT_FOR_DELIVERY: 'out for delivery',
  DELIVERED: 'delivered',
  CANCELLED: 'cancelled',
}

export function ChatScreen({
  token,
  user,
  onLogout,
  onUserUpdate,
}: {
  token: string
  user: User
  onLogout: () => void
  onUserUpdate: (u: User) => void
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [cart, setCart] = useState<Cart | null>(null)
  const [cartLoading, setCartLoading] = useState(true)
  const [preview, setPreview] = useState<PreviewStatus>({
    awaitingConfirmation: false,
    expiresAt: null,
    highValueAckNeeded: false,
  })
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const [discoverOpen, setDiscoverOpen] = useState(false)
  const [preferences, setPreferences] = useState<Preferences | null>(null)
  const [voicePrefs, setVoicePrefsState] = useState(() => loadVoicePrefs())
  const [replyLanguage, setReplyLanguage] = useState<GenieLanguage>('en')
  const [speaking, setSpeaking] = useState(false)
  const [hasReplayableReply, setHasReplayableReply] = useState(false)
  const conversationId = useRef<string | undefined>(undefined)
  const lastUserText = useRef<string>('')
  const lastAssistantText = useRef<string>('')
  const scrollRef = useRef<HTMLDivElement>(null)
  const voiceOutputOn = voicePrefs.voiceOutputOn

  function setVoicePrefs(patch: Partial<typeof voicePrefs>) {
    setVoicePrefsState((v) => {
      const next = { ...v, ...patch }
      saveVoicePrefs(next)
      return next
    })
  }

  function speakText(text: string, language: GenieLanguage) {
    lastAssistantText.current = text
    setSpeaking(true)
    speak(text, { language, rate: voicePrefs.rate, onEnd: () => setSpeaking(false) })
  }

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    getPreferences(token)
      .then(setPreferences)
      .catch(() => setPreferences(null))
  }, [token])

  useEffect(() => {
    // Hydrate the cart from the authenticated user's own server state on mount
    // and whenever the token changes (login/logout/user switch), so a page
    // refresh never shows a wrongly-empty cart while the real one is loading,
    // and a previous user's cart can never leak into the next session.
    let cancelled = false
    setCart(null)
    setCartLoading(true)
    getCart(token)
      .then((c) => {
        if (!cancelled) setCart(c)
      })
      .catch(() => {
        if (!cancelled) setCart(null)
      })
      .finally(() => {
        if (!cancelled) setCartLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token])

  function newConversation() {
    // A fresh conversation id only -- the cart/order state is the user's real
    // server-side commerce state, not chat history, and must survive this.
    conversationId.current = undefined
    stopSpeaking()
    setSpeaking(false)
    setHasReplayableReply(false)
    setMessages([])
    setPreview({ awaitingConfirmation: false, expiresAt: null, highValueAckNeeded: false })
  }

  function pushSystemMessage(text: string) {
    setMessages((m) => [...m, { id: genMessageId(), role: 'assistant', text, toolCalls: [], system: true }])
  }

  function handleOrderStatusChange(order: OrderStatus) {
    const label = STATUS_LABELS[order.status] ?? order.status.toLowerCase()
    const text = `Order update: your order is now ${label}.`
    pushSystemMessage(text)
    if (voiceOutputOn) speakText(text, replyLanguage)
  }

  function handleReordered(skipped: { name: string; reason: string }[]) {
    pushSystemMessage(
      skipped.length === 0
        ? 'Added your past order back to the cart. Ask Genie to preview it before confirming.'
        : `Added what's still available back to the cart. Skipped: ${skipped.map((s) => s.name).join(', ')}.`,
    )
  }

  async function send(text: string) {
    if (!text.trim() || busy) return
    stopSpeaking() // a new turn starting should never be drowned out by the last one
    setSpeaking(false)
    lastUserText.current = text
    setBusy(true)
    const assistantId = genMessageId()
    setMessages((m) => [
      ...m,
      { id: genMessageId(), role: 'user', text, toolCalls: [] },
      { id: assistantId, role: 'assistant', text: '', toolCalls: [] },
    ])
    setInput('')
    let fullText = ''
    let turnLanguage: GenieLanguage = replyLanguage
    const requestedLanguage = voicePrefs.language === 'auto' ? undefined : voicePrefs.language
    // Update the one message this turn owns, by its stable id -- never "the
    // last array entry", which a concurrent system notification (order
    // tracking, reorder) could otherwise push past (section 2.4 of the
    // Dec 2026 audit).
    function updateAssistant(patch: (msg: ChatMessage) => ChatMessage) {
      setMessages((m) => m.map((msg) => (msg.id === assistantId ? patch(msg) : msg)))
    }
    try {
      for await (const ev of streamChat(token, {
        message: text,
        conversation_id: conversationId.current,
        language: requestedLanguage,
      })) {
        if (ev.event === 'token') {
          fullText += (ev.data.text as string) ?? ''
          const text_ = fullText
          updateAssistant((msg) => ({ ...msg, text: text_ }))
        } else if (ev.event === 'tool_call_start') {
          const name = ev.data.name as string
          const args = ev.data.args as Record<string, unknown>
          updateAssistant((msg) => ({ ...msg, toolCalls: [...msg.toolCalls, { name, args }] }))
        } else if (ev.event === 'tool_call_end') {
          const result = ev.data.result as string
          updateAssistant((msg) => {
            const calls = [...msg.toolCalls]
            const idx = calls.map((c, i) => (c.result === undefined ? i : -1)).filter((i) => i >= 0).pop()
            if (idx !== undefined) calls[idx] = { ...calls[idx], result }
            return { ...msg, toolCalls: calls }
          })
        } else if (ev.event === 'error') {
          updateAssistant((msg) => ({ ...msg, failed: true }))
        } else if (ev.event === 'cart') {
          setCart(cartFromEvent(ev.data))
        } else if (ev.event === 'done') {
          conversationId.current = ev.data.conversation_id as string
          turnLanguage = ((ev.data.language as GenieLanguage) ?? turnLanguage) || 'en'
          setReplyLanguage(turnLanguage)
          setPreview({
            awaitingConfirmation: Boolean(ev.data.awaiting_confirmation),
            expiresAt: (ev.data.confirmation_expires_at as string) ?? null,
            highValueAckNeeded: Boolean(ev.data.high_value_ack_needed),
          })
        }
      }
      if (fullText) {
        lastAssistantText.current = fullText
        setHasReplayableReply(true)
      }
      if (voiceOutputOn && fullText) speakText(fullText, turnLanguage)
    } catch {
      updateAssistant((msg) => ({ ...msg, failed: true }))
    } finally {
      setBusy(false)
    }
  }

  function retry(failedId: string) {
    const failedMsg = messages.find((m) => m.id === failedId)
    const mutated = failedMsg?.toolCalls.some((tc) => MUTATING_TOOLS.has(tc.name) && tc.result !== undefined)
    if (mutated) {
      // A mutating tool may already have gone through before the connection
      // dropped -- reconcile the real server state instead of blindly
      // resending the same text, which could duplicate it.
      getCart(token)
        .then(setCart)
        .catch(() => {})
      pushSystemMessage("Reconnected and refreshed your cart -- please check it before trying again.")
    } else {
      send(lastUserText.current)
    }
  }

  const cartCount = cart?.items.reduce((n, it) => n + it.quantity, 0) ?? 0
  const usualDish = preferences?.top_dishes[0]

  async function startGroupOrder(restaurantId: string) {
    try {
      const group = await createGroupOrder(token, restaurantId)
      // Query param, not /group/:token -- see App.tsx's comment: `/` always
      // resolves without a server-side SPA rewrite, a nested path doesn't.
      window.location.href = `/?group=${group.token}`
    } catch (err) {
      pushSystemMessage(err instanceof ApiError ? err.message : 'Could not start a group order')
    }
  }

  const ordersPanel = (
    <>
      <CartPanel
        token={token}
        cart={cart}
        busy={busy}
        preview={preview}
        onConfirm={() => send('Yes, place the order.')}
        onCartChange={setCart}
        budget={user.budget}
        address={user.address}
        loading={cartLoading}
        onStartGroupOrder={startGroupOrder}
      />
      <OrderTracking token={token} onStatusChange={handleOrderStatusChange} />
      <OrderHistory token={token} onCartChange={setCart} onReordered={handleReordered} />
    </>
  )

  return (
    <div className="flex min-h-screen flex-col bg-cream-50">
      <header className="flex items-center justify-between border-b border-neutral-200/70 bg-white px-4 py-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-orange-600 text-base">
            &#127859;
          </span>
          <div>
            <h1 className="font-display text-base font-semibold tracking-tight text-neutral-900">twiggy</h1>
            <p className="text-xs text-neutral-500">Powered by Genie AI</p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 sm:gap-3">
          <select
            value={voicePrefs.language}
            onChange={(e) => setVoicePrefs({ language: e.target.value as LanguagePref })}
            title="Reply language"
            className="rounded-full border border-neutral-200 bg-white px-1.5 py-1 text-xs text-neutral-600 sm:px-2"
          >
            {LANGUAGE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          {speechSynthesisSupported() && (
            <>
              <button
                onClick={() => {
                  const next = !voiceOutputOn
                  setVoicePrefs({ voiceOutputOn: next })
                  if (!next) {
                    stopSpeaking()
                    setSpeaking(false)
                  }
                }}
                title={voiceOutputOn ? 'Voice replies on -- click to mute' : 'Turn on voice replies'}
                className={'text-xs ' + (voiceOutputOn ? 'text-orange-600' : 'text-neutral-400 hover:text-neutral-600')}
              >
                {voiceOutputOn ? '\u{1F50A}' : '\u{1F507}'}
              </button>
              {voiceOutputOn && (
                <select
                  value={voicePrefs.rate}
                  onChange={(e) => setVoicePrefs({ rate: Number(e.target.value) })}
                  title="Speech rate"
                  className="hidden rounded-full border border-neutral-200 bg-white px-1 py-1 text-xs text-neutral-600 sm:block"
                >
                  <option value={0.75}>0.75x</option>
                  <option value={1}>1x</option>
                  <option value={1.25}>1.25x</option>
                  <option value={1.5}>1.5x</option>
                </select>
              )}
              {speaking ? (
                <button
                  onClick={() => {
                    stopSpeaking()
                    setSpeaking(false)
                  }}
                  title="Stop speaking"
                  className="text-xs text-neutral-400 hover:text-neutral-600"
                >
                  &#9209;
                </button>
              ) : (
                voiceOutputOn &&
                hasReplayableReply && (
                  <button
                    onClick={() => speakText(lastAssistantText.current, replyLanguage)}
                    title="Replay last reply"
                    className="text-xs text-neutral-400 hover:text-neutral-600"
                  >
                    &#8635;
                  </button>
                )
              )}
            </>
          )}
          <button
            onClick={() => setProfileOpen(true)}
            className="hidden items-center gap-1 text-xs text-neutral-500 hover:text-orange-600 sm:flex"
          >
            &#128205; {user.city}
            <span className="text-neutral-300">&middot;</span>
            edit
          </button>
          <button
            onClick={() => setDiscoverOpen(true)}
            title="Browse restaurants with filters -- no chat message needed"
            className="text-xs text-neutral-400 hover:text-neutral-600"
          >
            Explore food
          </button>
          <button
            onClick={newConversation}
            disabled={messages.length === 0}
            title="Start a new conversation (your cart and orders are unaffected)"
            className="text-xs text-neutral-400 hover:text-neutral-600 disabled:opacity-40"
          >
            New chat
          </button>
          <button onClick={onLogout} className="text-xs text-neutral-400 hover:text-neutral-600">
            Log out
          </button>
        </div>
      </header>
      {(user.diet !== 'nonveg' || (user.allergens?.length ?? 0) > 0 || user.budget != null) && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-neutral-200/70 bg-cream-100/60 px-4 py-1.5">
          <span className="text-[11px] text-neutral-500">Genie always respects:</span>
          {user.diet !== 'nonveg' && (
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium capitalize text-emerald-700">
              {user.diet}
            </span>
          )}
          {(user.allergens ?? []).map((a) => (
            <span key={a} className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">
              No {a.replace('_', ' ')}
            </span>
          ))}
          {user.budget != null && (
            <span className="rounded-full bg-neutral-100 px-2 py-0.5 text-[11px] font-medium text-neutral-600">
              Default budget &#8377;{user.budget}
            </span>
          )}
        </div>
      )}

      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 p-4 md:flex-row">
        <div className="flex flex-1 flex-col rounded-2xl border border-neutral-200/70 bg-white shadow-sm">
          <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.length === 0 && (
              <div className="space-y-3 py-4">
                <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-orange-50 text-xl">
                  &#10024;
                </span>
                <p className="font-display text-lg font-medium text-neutral-800">
                  Hi{user.name ? ` ${user.name}` : ''}, what are you craving?
                </p>
                <p className="text-sm text-neutral-400">
                  Ask in plain English or Hinglish -- Genie will never relax your diet or allergy limits.
                </p>
                <div className="flex flex-wrap gap-2 pt-1">
                  {usualDish && (
                    <button
                      onClick={() => send(`Order me my usual, ${usualDish.name}`)}
                      className="rounded-full border border-orange-300 bg-orange-50 px-3 py-1.5 text-xs font-medium text-orange-700 transition-colors hover:border-orange-400"
                    >
                      &#11088; Order your usual: {usualDish.name}
                    </button>
                  )}
                  {CATEGORY_SHORTCUTS.map((c) => (
                    <button
                      key={c.label}
                      onClick={() => send(c.prompt)}
                      className="rounded-full border border-neutral-200 bg-cream-50 px-3 py-1.5 text-xs text-neutral-600 transition-colors hover:border-orange-300 hover:text-orange-600"
                    >
                      {c.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => {
              const isLast = i === messages.length - 1
              const loading = m.role === 'assistant' && busy && isLast && !m.text
              if (m.system) {
                return (
                  <div key={m.id} className="animate-fade-in-up flex justify-center">
                    <span className="rounded-full bg-emerald-50 px-3 py-1 text-[11px] font-medium text-emerald-700">
                      {m.text}
                    </span>
                  </div>
                )
              }
              return (
                <div key={m.id} className={'animate-fade-in-up flex gap-2 ' + (m.role === 'user' ? 'flex-row-reverse' : '')}>
                  {m.role === 'assistant' && (
                    <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-orange-50 text-sm">
                      &#10024;
                    </span>
                  )}
                  <div className={'min-w-0 flex-1 ' + (m.role === 'user' ? 'text-right' : 'text-left')}>
                    {loading ? (
                      <div className="inline-flex max-w-[85%] animate-pulse gap-1 rounded-2xl bg-neutral-100 px-3 py-2.5">
                        <span className="h-2 w-2 rounded-full bg-neutral-300" />
                        <span className="h-2 w-2 rounded-full bg-neutral-300" />
                        <span className="h-2 w-2 rounded-full bg-neutral-300" />
                      </div>
                    ) : (
                      <div
                        className={
                          'inline-block max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm text-left shadow-sm ' +
                          (m.role === 'user' ? 'bg-neutral-900 text-white' : 'bg-cream-100 text-neutral-800')
                        }
                      >
                        {m.text && <MessageText text={m.text} />}
                        {m.failed && (
                          <span className="flex items-center gap-2 text-neutral-500">
                            Connection hiccup.
                            <button
                              onClick={() => retry(m.id)}
                              className="font-medium text-orange-600 hover:underline"
                            >
                              Retry
                            </button>
                          </span>
                        )}
                      </div>
                    )}
                    {m.role === 'assistant' && (
                      <ResultCards calls={m.toolCalls} city={user.city} busy={busy} token={token} onCartChange={setCart} />
                    )}
                    {m.role === 'assistant' && <ToolCallTrace calls={m.toolCalls} />}
                  </div>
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
            <VoiceButton
              disabled={busy}
              onResult={(text) => setInput((v) => (v ? `${v} ${text}` : text))}
              language={voicePrefs.language === 'auto' ? replyLanguage : voicePrefs.language}
            />
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="What are you craving today?"
              disabled={busy}
              className="flex-1 rounded-full border border-neutral-300 bg-white px-4 py-2 text-sm outline-none transition-colors focus:border-orange-400 focus:ring-2 focus:ring-orange-100"
            />
            <button
              type="submit"
              disabled={busy}
              aria-label="Send"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-orange-600 text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              &#10148;
            </button>
          </form>
        </div>

        <div className="hidden w-72 shrink-0 space-y-4 md:block">{ordersPanel}</div>
      </div>

      {profileOpen && (
        <ProfileEditor token={token} user={user} onClose={() => setProfileOpen(false)} onSaved={onUserUpdate} />
      )}

      {discoverOpen && (
        <div
          className="fixed inset-0 z-30 flex items-start justify-center overflow-y-auto bg-black/20 p-4 pt-10 sm:pt-16"
          onClick={() => setDiscoverOpen(false)}
        >
          <div
            className="w-full max-w-2xl rounded-2xl border border-neutral-200 bg-white p-4 shadow-lg animate-fade-in-up"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="font-display text-sm font-semibold text-neutral-900">Explore food</h3>
              <button onClick={() => setDiscoverOpen(false)} className="text-xs text-neutral-400 hover:text-neutral-600">
                Close
              </button>
            </div>
            <DiscoverPanel token={token} city={user.city} busy={busy} onCartChange={setCart} />
          </div>
        </div>
      )}

      {cartCount > 0 && (
        <button
          onClick={() => setDrawerOpen(true)}
          className="fixed inset-x-4 bottom-4 z-10 flex items-center justify-between rounded-full bg-neutral-900 px-4 py-3 text-sm font-medium text-white shadow-lg md:hidden"
        >
          <span>
            View cart &middot; {cartCount} item{cartCount > 1 ? 's' : ''}
          </span>
          <span>&#8377;{cart?.total} &rsaquo;</span>
        </button>
      )}
      <CartDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)}>
        {ordersPanel}
      </CartDrawer>
    </div>
  )
}
