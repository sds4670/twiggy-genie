import { useState } from 'react'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import { GroupOrderPage } from './components/GroupOrderPage'
import type { User } from './types'

// Not a router dependency: the only "route" this app has besides the main
// screen is a shared group-order link. It's a `?group=<token>` query param on
// the root path, not `/group/:token`, because Render's static hosting doesn't
// reliably apply an SPA rewrite for a cold-opened nested path in production --
// `/` always resolves, so a query param needs no server-side rewrite at all.
// The old path form is kept working too (useful for local dev).
const PENDING_GROUP_KEY = 'twiggy_pending_group'

function groupTokenFromUrl(): string | null {
  const fromQuery = new URLSearchParams(window.location.search).get('group')
  if (fromQuery) return fromQuery
  if (window.location.pathname.startsWith('/group/')) {
    return window.location.pathname.slice('/group/'.length)
  }
  return null
}

// A friend may not be logged in yet when they open the link -- stash the
// token across the login/signup screen (sessionStorage survives a reload,
// unlike plain component state) and return to the group screen afterwards.
const urlGroupToken = groupTokenFromUrl()
if (urlGroupToken) sessionStorage.setItem(PENDING_GROUP_KEY, urlGroupToken)

const TOKEN_KEY = 'twiggy_token'
const USER_KEY = 'twiggy_user'

function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY))
  const [user, setUser] = useState<User | null>(() => {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as User) : null
  })
  const [groupToken, setGroupToken] = useState<string | null>(
    () => urlGroupToken ?? sessionStorage.getItem(PENDING_GROUP_KEY),
  )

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

  function exitGroupOrder() {
    sessionStorage.removeItem(PENDING_GROUP_KEY)
    setGroupToken(null)
    window.history.replaceState({}, '', '/')
  }

  if (!token || !user) return <AuthScreen onAuth={onAuth} />
  if (groupToken) return <GroupOrderPage token={token} user={user} groupToken={groupToken} onExit={exitGroupOrder} />
  return <ChatScreen token={token} user={user} onLogout={onLogout} onUserUpdate={onUserUpdate} />
}

export default App
