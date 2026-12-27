import type { Cart, GroupOrder, MenuResult, Order, OrderStatus, Preferences, SearchRestaurantsResult, User } from './types'

const BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, token: string | null, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.headers || {}),
    },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new ApiError(res.status, body.detail || body.error?.message || res.statusText)
  }
  return res.json()
}

/** Cheap, unauthenticated readiness probe -- used to detect a Render
 * free-tier cold start before the user's first real request hits it. Never
 * throws: a failure (network error, timeout, 5xx) just means "not ready
 * yet", not an application error. */
export async function checkHealth(signal?: AbortSignal): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/health`, { signal })
    return res.ok
  } catch {
    return false
  }
}

export interface AuthResult {
  token: string
  user: User
}

export interface ProfileFields {
  city: string
  diet: string
  allergens?: string[]
  budget?: number
  address?: string
}

export function signup(body: ProfileFields & { email: string; password: string; name?: string }):
  Promise<AuthResult> {
  return request('/api/auth/signup', null, { method: 'POST', body: JSON.stringify(body) })
}

export function login(body: { email: string; password: string }): Promise<AuthResult> {
  return request('/api/auth/login', null, { method: 'POST', body: JSON.stringify(body) })
}

export function evalToken(body: ProfileFields): Promise<{ token: string }> {
  return request('/api/eval/token', null, { method: 'POST', body: JSON.stringify(body) })
}

export function getProfile(token: string): Promise<User> {
  return request('/api/profile', token)
}

export function putProfile(token: string, body: ProfileFields): Promise<User> {
  return request('/api/profile', token, { method: 'PUT', body: JSON.stringify(body) })
}

export function getCart(token: string): Promise<Cart> {
  return request('/api/cart', token)
}

export interface RestaurantSearchFilters {
  query?: string
  cuisine?: string
  max_price?: number
  max_eta_min?: number
  min_rating?: number
  spice?: number
  limit?: number
}

export function searchRestaurants(
  token: string,
  filters: RestaurantSearchFilters,
): Promise<SearchRestaurantsResult & { applied_constraints: { diet: string; allergens: string[]; max_total: number | null; max_eta_min: number | null } }> {
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(filters)) {
    if (v !== undefined && v !== '') params.set(k, String(v))
  }
  return request(`/api/restaurants/search?${params.toString()}`, token)
}

export function getRestaurantMenu(token: string, restaurantId: string): Promise<MenuResult> {
  return request(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`, token)
}

export function addCartItem(
  token: string,
  body: { dish_id: string; quantity?: number; operation?: 'add' | 'set' | 'remove' | 'swap'; replace_dish_id?: string },
): Promise<Cart> {
  return request('/api/cart/item', token, { method: 'POST', body: JSON.stringify(body) })
}

export function clearCart(token: string): Promise<Cart> {
  return request('/api/cart/clear', token, { method: 'POST' })
}

export function trackOrder(token: string, orderId?: string): Promise<OrderStatus> {
  const q = orderId ? `?order_id=${encodeURIComponent(orderId)}` : ''
  return request(`/api/orders/track${q}`, token)
}

export function cancelOrder(token: string, orderId: string): Promise<OrderStatus> {
  return request(`/api/orders/${orderId}/cancel`, token, { method: 'POST' })
}

export function listOrders(token: string): Promise<{ orders: Order[] }> {
  return request('/api/orders', token)
}

export function getPreferences(token: string): Promise<Preferences> {
  return request('/api/preferences', token)
}

export interface ReorderResult {
  cart: Cart
  added: string[]
  skipped: { dish_id: string; name: string; reason: string }[]
}

export function reorderOrder(token: string, orderId: string): Promise<ReorderResult> {
  return request(`/api/orders/${orderId}/reorder`, token, { method: 'POST' })
}

export interface PreviewResult {
  confirmation_id: string
  expires_at: string
  total: number
  eta_min: number | null
  requires_high_value_ack: boolean
}

export function previewOrder(token: string): Promise<PreviewResult> {
  return request('/api/orders/preview', token, { method: 'POST' })
}

export function confirmOrder(
  token: string,
  confirmationId: string,
  acknowledgeHighValue = false,
): Promise<Order> {
  const q = new URLSearchParams({
    confirmation_id: confirmationId,
    acknowledge_high_value: String(acknowledgeHighValue),
  })
  return request(`/api/orders/confirm?${q.toString()}`, token, { method: 'POST' })
}

interface SSEEvent {
  event: string
  data: Record<string, unknown>
}

/** Shared parser for the backend's `event: X\ndata: {...}\n\n` SSE framing,
 * used by both the chat stream (POST) and the order-status stream (GET). */
async function* parseSSE(res: Response): AsyncGenerator<SSEEvent> {
  if (!res.ok || !res.body) {
    const errBody = await res.json().catch(() => ({}))
    throw new ApiError(res.status, errBody.detail || res.statusText)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let sep
    while ((sep = buffer.indexOf('\n\n')) !== -1) {
      const block = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      const eventLine = block.split('\n').find((l) => l.startsWith('event: '))
      const dataLine = block.split('\n').find((l) => l.startsWith('data: '))
      if (eventLine && dataLine) {
        yield { event: eventLine.slice('event: '.length).trim(), data: JSON.parse(dataLine.slice('data: '.length)) }
      }
    }
  }
}

export interface ChatEvent {
  event: 'token' | 'tool_call_start' | 'tool_call_end' | 'cart' | 'done' | 'error'
  data: Record<string, unknown>
}

/** Parses the backend's `event: X\ndata: {...}\n\n` SSE stream from a POST response. */
export async function* streamChat(
  token: string,
  body: { message: string; conversation_id?: string; language?: string },
): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${BASE}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  })
  yield* parseSSE(res) as AsyncGenerator<ChatEvent>
}

export interface OrderStreamEvent {
  event: 'status' | 'done' | 'error'
  data: Record<string, unknown>
}

/** A genuine server-push stream for one order's status (backend/app/api/orders.py
 * GET /api/orders/stream) -- the server only emits when the real status actually
 * changed, so the client never has to poll to feel "live". */
export async function* streamOrderStatus(token: string, orderId?: string): AsyncGenerator<OrderStreamEvent> {
  const q = orderId ? `?order_id=${encodeURIComponent(orderId)}` : ''
  const res = await fetch(`${BASE}/api/orders/stream${q}`, { headers: { Authorization: `Bearer ${token}` } })
  yield* parseSSE(res) as AsyncGenerator<OrderStreamEvent>
}

export function cartFromEvent(data: Record<string, unknown>): Cart {
  return data as unknown as Cart
}

// ---- Group orders (shared-link, REST-only -- CLAUDE.md #2: not an MCP tool) ----

export function createGroupOrder(token: string, restaurantId: string): Promise<GroupOrder> {
  return request('/api/group-orders', token, { method: 'POST', body: JSON.stringify({ restaurant_id: restaurantId }) })
}

export function getGroupOrder(token: string, groupToken: string): Promise<GroupOrder> {
  return request(`/api/group-orders/${encodeURIComponent(groupToken)}`, token)
}

export function addGroupOrderItem(
  token: string,
  groupToken: string,
  body: { dish_id: string; quantity?: number },
): Promise<GroupOrder> {
  return request(`/api/group-orders/${encodeURIComponent(groupToken)}/items`, token, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function removeGroupOrderItem(token: string, groupToken: string, itemId: string): Promise<GroupOrder> {
  return request(`/api/group-orders/${encodeURIComponent(groupToken)}/items/${encodeURIComponent(itemId)}`, token, {
    method: 'DELETE',
  })
}

export function finalizeGroupOrder(token: string, groupToken: string): Promise<Cart> {
  return request(`/api/group-orders/${encodeURIComponent(groupToken)}/finalize`, token, { method: 'POST' })
}

export function cancelGroupOrder(token: string, groupToken: string): Promise<{ token: string; status: string }> {
  return request(`/api/group-orders/${encodeURIComponent(groupToken)}/cancel`, token, { method: 'POST' })
}
