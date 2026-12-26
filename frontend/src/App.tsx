import { useState } from 'react'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import { GroupOrderPage } from './components/GroupOrderPage'
import type { User } from './types'

// A plain path check, not a router dependency: the only "route" this app has
// besides the main screen is a shared group-order link (/group/:token), which
// must work for a friend who opens it cold, not already in the chat screen.
const groupToken = window.location.pathname.startsWith('/group/')
  ? window.location.pathname.slice('/group/'.length)
  : null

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
  if (groupToken) return <GroupOrderPage token={token} user={user} groupToken={groupToken} />
  return <ChatScreen token={token} user={user} onLogout={onLogout} onUserUpdate={onUserUpdate} />
}

export default App
