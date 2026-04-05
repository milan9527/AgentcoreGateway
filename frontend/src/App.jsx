import React, { useState, useRef, useEffect } from 'react'

const API = import.meta.env.VITE_API_URL || '/api'

// ── Auth Hook ───────────────────────────────────────────────────────────────
function useAuth() {
  const [user, setUser] = useState(null)
  const [tokens, setTokens] = useState(null)
  const [authFlow, setAuthFlow] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const login = async (username, password) => {
    setLoading(true)
    setError(null)
    setAuthFlow([{ step: 1, action: 'Authenticating with Cognito...', status: 'pending' }])

    try {
      const res = await fetch(`${API}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })

      if (!res.ok) {
        const err = await res.json()
        throw new Error(err.detail || 'Login failed')
      }

      const data = await res.json()

      setAuthFlow([
        { step: 1, action: 'Cognito: User authenticated', status: 'done',
          detail: `User: ${data.user_claims.username}, ISS: ${data.user_claims.iss?.split('/').pop() || ''}` },
        { step: 2, action: 'AgentCore Identity: JWT → Agent token', status: data.agent_token ? 'done' : 'info',
          detail: data.agent_token_note },
        { step: 3, action: 'Ready: MCP Gateway inbound auth (JWT)', status: 'ready' },
        { step: 4, action: 'Ready: Gaming API outbound auth (API key)', status: 'ready' },
      ])

      setUser({
        username: data.user_claims.username,
        email: data.user_claims.email,
        sub: data.user_claims.sub,
      })
      setTokens({
        idToken: data.id_token,
        accessToken: data.access_token,
        agentToken: data.agent_token,
        expiresIn: data.expires_in,
      })
    } catch (e) {
      setError(e.message)
      setAuthFlow([{ step: 1, action: 'Cognito: Authentication failed', status: 'error', detail: e.message }])
    } finally {
      setLoading(false)
    }
  }

  const logout = () => {
    setUser(null)
    setTokens(null)
    setAuthFlow([])
  }

  return { user, tokens, authFlow, loading, error, login, logout }
}


// ── Login Screen ────────────────────────────────────────────────────────────
function LoginScreen({ onLogin, loading, error, authFlow }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  return (
    <div style={S.loginContainer}>
      <div style={S.loginCard}>
        <div style={{ fontSize: 64, marginBottom: 16 }}>🎮</div>
        <h1 style={{ color: '#fff', margin: '0 0 4px', fontSize: 28 }}>Nexus Gaming Platform</h1>
        <p style={{ color: '#a0a0b0', margin: '0 0 24px', fontSize: 13 }}>
          Sign in with Amazon Cognito → AgentCore Identity → MCP Gateway
        </p>

        {error && <div style={S.errorBox}>{error}</div>}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <label style={S.label}>Username</label>
          <input style={S.input} value={username} onChange={e => setUsername(e.target.value)}
            placeholder="Username" aria-label="Username" />
          <label style={S.label}>Password</label>
          <input style={S.input} type="password" value={password}
            onChange={e => setPassword(e.target.value)} placeholder="Password" aria-label="Password"
            onKeyDown={e => e.key === 'Enter' && !loading && onLogin(username, password)} />
          <button style={{...S.btn, opacity: loading ? 0.6 : 1}} disabled={loading}
            onClick={() => onLogin(username, password)}>
            {loading ? 'Authenticating...' : '🔐 Sign In with Cognito'}
          </button>
        </div>

        {/* Auth Flow Visualization */}
        <div style={S.flowBox}>
          <h3 style={{ color: '#f59e0b', margin: '0 0 12px', fontSize: 13 }}>🔐 Authentication Flow</h3>
          {authFlow.length === 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {[
                '1. User → Cognito: username/password → ID token + access token',
                '2. ID token → AgentCore Identity → Agent token (bound to user)',
                '3. Agent token → MCP Gateway (inbound JWT auth)',
                '4. MCP Gateway → Gaming API (outbound API key auth)',
              ].map((text, i) => (
                <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#707090', fontSize: 12 }}>
                  <span style={S.stepDot}>{i + 1}</span><span>{text.split('. ')[1]}</span>
                </div>
              ))}
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {authFlow.map((f, i) => (
                <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12 }}>
                  <span style={{
                    ...S.stepDot,
                    background: f.status === 'done' ? '#22c55e' : f.status === 'error' ? '#ef4444' :
                      f.status === 'pending' ? '#f59e0b' : '#6366f1',
                  }}>{f.step}</span>
                  <div>
                    <div style={{ color: f.status === 'error' ? '#ef4444' : '#c0c0d0' }}>{f.action}</div>
                    {f.detail && <div style={{ color: '#707090', fontSize: 11, marginTop: 2 }}>{f.detail}</div>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <p style={{ color: '#505060', fontSize: 11, marginTop: 16 }}>
          Secured by Amazon Cognito User Pool.
        </p>
      </div>
    </div>
  )
}


// ── Chat Message ────────────────────────────────────────────────────────────
function ChatMessage({ msg }) {
  const isUser = msg.role === 'user'
  return (
    <div style={{
      ...S.msg, alignSelf: isUser ? 'flex-end' : 'flex-start',
      background: isUser ? '#6366f1' : '#1e1e2e', maxWidth: '80%',
    }}>
      <div style={{ fontSize: 11, marginBottom: 4, opacity: 0.7 }}>
        {isUser ? '🧑 You' : '🤖 Nexus Agent'}
      </div>
      <div style={{ whiteSpace: 'pre-wrap' }}>{msg.content}</div>
      {msg.toolCalls?.length > 0 && (
        <div style={S.toolCallBox}>
          {msg.toolCalls.map((tc, i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11 }}>
              <span style={{ color: '#f59e0b' }}>⚡</span>
              <span style={{ color: '#6366f1', fontWeight: 600 }}>{tc.tool}</span>
              <span style={{ color: '#707090' }}>{JSON.stringify(tc.input).substring(0, 50)}</span>
            </div>
          ))}
        </div>
      )}
      {msg.authFlow?.length > 0 && (
        <div style={{...S.toolCallBox, borderLeft: '2px solid #f59e0b'}}>
          <div style={{ fontSize: 10, color: '#f59e0b', marginBottom: 4 }}>Auth Flow for this request:</div>
          {msg.authFlow.map((f, i) => (
            <div key={i} style={{ fontSize: 10, color: '#a0a0b0' }}>
              {f.step}. {f.action} {f.detail ? `— ${f.detail}` : ''}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ── Sidebar Panels ──────────────────────────────────────────────────────────
function AuthPanel({ user, tokens, authFlow }) {
  return (
    <div style={S.panel}>
      <h3 style={S.panelTitle}>🔐 Auth Status</h3>
      <div style={{ fontSize: 12, color: '#c0c0d0' }}>
        <div>User: <span style={{ color: '#22c55e' }}>{user.username}</span></div>
        <div>Sub: <span style={{ color: '#707090' }}>{user.sub?.substring(0, 16)}...</span></div>
        <div style={{ marginTop: 8 }}>
          <div style={{ color: '#f59e0b', fontSize: 11 }}>Cognito ID Token</div>
          <div style={S.tokenPreview}>{tokens.idToken?.substring(0, 40)}...</div>
        </div>
        {tokens.agentToken && (
          <div style={{ marginTop: 6 }}>
            <div style={{ color: '#f59e0b', fontSize: 11 }}>AgentCore Agent Token</div>
            <div style={S.tokenPreview}>{tokens.agentToken}</div>
          </div>
        )}
      </div>
      <div style={{ marginTop: 10 }}>
        {authFlow.map((f, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, marginBottom: 3 }}>
            <span style={{
              width: 8, height: 8, borderRadius: '50%', flexShrink: 0,
              background: f.status === 'done' ? '#22c55e' : f.status === 'ready' ? '#6366f1' : '#f59e0b',
            }} />
            <span style={{ color: '#a0a0b0' }}>{f.action}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function ArchPanel() {
  return (
    <div style={S.panel}>
      <h3 style={S.panelTitle}>🏗️ Architecture</h3>
      {[
        { icon: '🌐', name: 'React App', label: 'Cognito Login' },
        { icon: '🤖', name: 'Agent Backend', label: 'Strands + AgentCore Identity' },
        { icon: '🔐', name: 'MCP Gateway', label: 'Inbound: JWT | Outbound: API Key' },
        { icon: '🎮', name: 'Gaming API', label: 'REST Microservice' },
      ].map((b, i) => (
        <React.Fragment key={i}>
          {i > 0 && <div style={{ textAlign: 'center', color: '#6366f1', fontSize: 14 }}>↓</div>}
          <div style={S.archBox}>
            <span>{b.icon}</span>
            <div><div style={{ fontSize: 12 }}>{b.name}</div><div style={{ fontSize: 10, color: '#707090' }}>{b.label}</div></div>
          </div>
        </React.Fragment>
      ))}
    </div>
  )
}

function ToolsPanel({ tools }) {
  return (
    <div style={S.panel}>
      <h3 style={S.panelTitle}>🛠️ MCP Tools ({tools.length})</h3>
      {tools.length === 0 ? (
        <p style={{ color: '#707090', fontSize: 12 }}>Send a message to discover tools...</p>
      ) : (
        tools.map((t, i) => (
          <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: '#c0c0d0', marginBottom: 3 }}>
            <span style={{ color: '#22c55e', fontSize: 8 }}>●</span>{t}
          </div>
        ))
      )}
    </div>
  )
}

// ── Suggestions ─────────────────────────────────────────────────────────────
const SUGGESTIONS = [
  "What's my player profile?",
  "Show my legendary items",
  "Find me a Battle Royale match",
  "Show the top 5 leaderboard",
  "Who are the Mage class leaders?",
  "Tell me about my guild",
  "Craft a Moonlight Katana",
  "What game modes are available?",
]


// ── Dashboard ───────────────────────────────────────────────────────────────
function Dashboard({ user, tokens, authFlow, onLogout }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [tools, setTools] = useState([])
  const endRef = useRef(null)

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages])

  const send = async (text) => {
    if (!text.trim() || loading) return
    setMessages(prev => [...prev, { role: 'user', content: text }])
    setInput('')
    setLoading(true)

    try {
      const res = await fetch(`${API}/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${tokens.idToken}`,
        },
        body: JSON.stringify({ message: text }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      setMessages(prev => [...prev, {
        role: 'agent', content: data.response,
        toolCalls: data.tool_calls, authFlow: data.auth_flow,
      }])
      if (data.tools_available?.length) setTools(data.tools_available)
    } catch (e) {
      setMessages(prev => [...prev, { role: 'agent', content: `Error: ${e.message}` }])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={S.dashboard}>
      <header style={S.header}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span style={{ fontSize: 28 }}>🎮</span>
          <h1 style={{ margin: 0, fontSize: 20 }}>Nexus Gaming</h1>
          <span style={S.badge}>AgentCore MCP Gateway + Identity</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span style={{ color: '#22c55e', fontSize: 12 }}>● Authenticated</span>
          <span style={{ color: '#a0a0b0', fontSize: 13 }}>⚔️ {user.username}</span>
          <button style={S.logoutBtn} onClick={onLogout}>Sign Out</button>
        </div>
      </header>

      <div style={S.main}>
        <aside style={S.sidebar}>
          <AuthPanel user={user} tokens={tokens} authFlow={authFlow} />
          <ArchPanel />
          <ToolsPanel tools={tools} />
        </aside>

        <main style={S.chatArea}>
          <div style={S.chatMessages}>
            {messages.length === 0 && (
              <div style={{ textAlign: 'center', padding: '40px 20px' }}>
                <h2 style={{ color: '#fff' }}>Welcome, {user.username}! 🎮</h2>
                <p style={{ color: '#707090', fontSize: 13 }}>
                  Authenticated via Cognito → AgentCore Identity. Every message flows through the full auth chain.
                </p>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center', marginTop: 20 }}>
                  {SUGGESTIONS.map((s, i) => (
                    <button key={i} style={S.sugBtn} onClick={() => send(s)}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => <ChatMessage key={i} msg={m} />)}
            {loading && (
              <div style={{...S.msg, alignSelf: 'flex-start', background: '#1e1e2e', color: '#a0a0b0'}}>
                🤖 Thinking... (Cognito JWT → AgentCore → MCP Gateway → Gaming API)
              </div>
            )}
            <div ref={endRef} />
          </div>

          <div style={S.inputArea}>
            <input style={S.chatInput} value={input} onChange={e => setInput(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && send(input)} disabled={loading}
              placeholder="Ask the gaming agent..." aria-label="Chat message" />
            <button style={S.sendBtn} onClick={() => send(input)} disabled={loading || !input.trim()}>Send</button>
          </div>
        </main>
      </div>
    </div>
  )
}

// ── App ─────────────────────────────────────────────────────────────────────
export default function App() {
  const { user, tokens, authFlow, loading, error, login, logout } = useAuth()
  if (!user) return <LoginScreen onLogin={login} loading={loading} error={error} authFlow={authFlow} />
  return <Dashboard user={user} tokens={tokens} authFlow={authFlow} onLogout={logout} />
}


// ── Styles ──────────────────────────────────────────────────────────────────
const S = {
  loginContainer: {
    minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
    background: 'linear-gradient(135deg, #0f0f1a 0%, #1a1a2e 50%, #16213e 100%)',
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
  },
  loginCard: {
    background: '#1e1e2e', borderRadius: 16, padding: 40, maxWidth: 480, width: '100%',
    textAlign: 'center', border: '1px solid #2d2d44',
  },
  label: { color: '#a0a0b0', fontSize: 12, textAlign: 'left' },
  input: {
    padding: '10px 14px', borderRadius: 8, border: '1px solid #3d3d5c',
    background: '#12121e', color: '#fff', fontSize: 14, outline: 'none',
  },
  btn: {
    padding: '12px 24px', borderRadius: 8, border: 'none', background: '#6366f1',
    color: '#fff', fontSize: 15, cursor: 'pointer', fontWeight: 600, marginTop: 4,
  },
  errorBox: {
    background: '#ef444420', border: '1px solid #ef4444', borderRadius: 8,
    padding: '8px 12px', color: '#ef4444', fontSize: 13, marginBottom: 12,
  },
  flowBox: {
    marginTop: 24, padding: 16, background: '#12121e', borderRadius: 10, textAlign: 'left',
  },
  stepDot: {
    width: 20, height: 20, borderRadius: '50%', background: '#6366f1', color: '#fff',
    display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 10,
    fontWeight: 700, flexShrink: 0,
  },
  dashboard: {
    minHeight: '100vh', display: 'flex', flexDirection: 'column', background: '#0f0f1a',
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif', color: '#fff',
  },
  header: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '10px 20px', background: '#1a1a2e', borderBottom: '1px solid #2d2d44',
  },
  badge: {
    padding: '3px 8px', borderRadius: 10, background: '#f59e0b22', color: '#f59e0b', fontSize: 10, fontWeight: 600,
  },
  logoutBtn: {
    padding: '5px 12px', borderRadius: 6, border: '1px solid #3d3d5c',
    background: 'transparent', color: '#a0a0b0', cursor: 'pointer', fontSize: 12,
  },
  main: { display: 'flex', flex: 1, overflow: 'hidden' },
  sidebar: {
    width: 300, padding: 12, borderRight: '1px solid #2d2d44', overflowY: 'auto',
    display: 'flex', flexDirection: 'column', gap: 12,
  },
  panel: {
    background: '#1a1a2e', borderRadius: 10, padding: 14, border: '1px solid #2d2d44',
  },
  panelTitle: { margin: '0 0 10px', fontSize: 13, color: '#e0e0f0' },
  tokenPreview: {
    fontSize: 10, color: '#505060', fontFamily: 'monospace', wordBreak: 'break-all',
    background: '#0a0a14', padding: '4px 6px', borderRadius: 4, marginTop: 2,
  },
  archBox: {
    display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
    borderRadius: 6, border: '1px solid #2d2d44',
  },
  chatArea: { flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  chatMessages: {
    flex: 1, overflowY: 'auto', padding: 20, display: 'flex', flexDirection: 'column', gap: 10,
  },
  msg: { padding: '10px 14px', borderRadius: 10, fontSize: 13, lineHeight: 1.5, color: '#fff' },
  toolCallBox: {
    marginTop: 8, padding: 8, background: '#ffffff10', borderRadius: 6,
    display: 'flex', flexDirection: 'column', gap: 3,
  },
  sugBtn: {
    padding: '7px 12px', borderRadius: 16, border: '1px solid #3d3d5c',
    background: '#1a1a2e', color: '#c0c0d0', cursor: 'pointer', fontSize: 11,
  },
  inputArea: {
    display: 'flex', gap: 8, padding: '12px 20px', borderTop: '1px solid #2d2d44', background: '#1a1a2e',
  },
  chatInput: {
    flex: 1, padding: '10px 14px', borderRadius: 8, border: '1px solid #3d3d5c',
    background: '#12121e', color: '#fff', fontSize: 13, outline: 'none',
  },
  sendBtn: {
    padding: '10px 20px', borderRadius: 8, border: 'none', background: '#6366f1',
    color: '#fff', cursor: 'pointer', fontWeight: 600, fontSize: 13,
  },
}
