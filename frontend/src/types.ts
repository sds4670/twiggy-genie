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
  eta_min: number | null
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

export type Role = 'user' | 'assistant'

export interface ToolCall {
  name: string
  args: Record<string, unknown>
  result?: string
}

export interface ChatMessage {
  role: Role
  text: string
  toolCalls: ToolCall[]
}
