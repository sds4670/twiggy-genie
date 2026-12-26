export interface User {
  id: string
  email: string
  name: string
  city: string
  address: string
  diet: string
  allergens: string[]
  budget: number | null
}

export interface CartItem {
  dish_id: string
  name: string
  quantity: number
  unit_price: number
  subtotal: number
}

export interface Cart {
  cart_id: string | null
  items: CartItem[]
  total: number
  version: number
  restaurant_id: string | null
  restaurant_name: string | null
  eta_min: number | null
  /** The request-specific budget/ETA constraint actually active on this cart
   * (tighten-only), distinct from the user's own profile default -- null
   * means no request this round narrowed it further than the profile. */
  max_total: number | null
  max_eta_min: number | null
}

/** Surfaced from the agent's own state (see backend AgentState) purely so the
 * UI can disable "confirm & place order" when there's nothing valid to
 * confirm -- the real gate is still server-side (services/orders.py). */
export interface PreviewStatus {
  awaitingConfirmation: boolean
  expiresAt: string | null
  highValueAckNeeded: boolean
}

export interface OrderEvent {
  status: string
  at: string
}

export interface OrderStatus {
  order_id: string
  status: string
  total: number
  eta_min: number
  placed_at: string
  history: OrderEvent[]
}

export interface Order {
  order_id: string
  restaurant_id: string
  status: string
  total: number
  placed_at: string
  items: { dish_id: string; name: string; quantity: number }[]
}

export interface Preferences {
  order_count: number
  top_dishes: { dish_id: string; name: string; count: number }[]
  favorite_restaurant_id: string | null
}

export interface GroupOrderItem {
  item_id: string
  dish_id: string
  name: string
  quantity: number
  unit_price: number
  subtotal: number
  added_by: string
  user_id: string
}

export interface GroupOrder {
  token: string
  status: 'open' | 'locked' | 'cancelled'
  restaurant_id: string
  restaurant_name: string
  is_host: boolean
  host_user_id: string
  required_diet: string | null
  extra_allergens: string[]
  items: GroupOrderItem[]
  total: number
  expires_at: string
}

export type Role = 'user' | 'assistant'

export interface ToolCall {
  name: string
  args: Record<string, unknown>
  result?: string
}

/** Shapes of real `search_restaurants` / `get_menu` tool results (see
 * backend/app/services/search.py) -- used to render structured result cards
 * instead of parsing the model's free-text description. */
export interface SearchDish {
  dish_id: string
  name: string
  price: number
  veg_type: string
  jain_friendly: boolean
  spice_level: number
  allergens: string[]
  prep_minutes: number
  rating: number
  eta_min: number
}

export interface SearchRestaurant {
  restaurant_id: string
  name: string
  cuisine: string
  rating: number
  price_band: number
  dishes: SearchDish[]
}

export interface SearchRestaurantsResult {
  restaurants: SearchRestaurant[]
}

export interface MenuItem extends SearchDish {
  available: boolean
  eligible: boolean
  blocked_reasons: string[]
}

export interface MenuResult {
  restaurant_id: string
  name: string
  cuisine: string
  rating: number
  is_open: boolean
  items: MenuItem[]
}

export interface ChatMessage {
  /** Stable identity for this message, independent of its position in the
   * array -- a concurrent system notification (order-status update, reorder
   * confirmation) must never get applied to the wrong message just because it
   * happened to land while a streaming reply was also updating "the last
   * one" (section 2.4 of the Dec 2026 audit). */
  id: string
  role: Role
  text: string
  toolCalls: ToolCall[]
  failed?: boolean
  /** An inline status note (e.g. "Your order is now out for delivery"), not an
   * actual LLM reply -- rendered distinctly, never sent back as conversation
   * history. */
  system?: boolean
}
