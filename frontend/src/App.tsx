import { useState } from 'react'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import type { User } from './types'

const TOKEN_KEY = 'twiggy_token'
const USER_KEY = 'twiggy_user'

function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY))
  const [user, setUser] = useState<User | null>(() => {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as User) : null
  })

  function onAuth(t: string, u: User) {
    localStorage.setItem(TOKEN_KEY, t)
    localStorage.setItem(USER_KEY, JSON.stringify(u))
    setToken(t)
    setUser(u)
  }

  function onLogout() {
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
    setToken(null)
    setUser(null)
  }

  function onUserUpdate(u: User) {
    localStorage.setItem(USER_KEY, JSON.stringify(u))
    setUser(u)
  }

  if (!token || !user) return <AuthScreen onAuth={onAuth} />
  return <ChatScreen token={token} user={user} onLogout={onLogout} onUserUpdate={onUserUpdate} />
}

export default App
