import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router'
import { Layout } from './components/Layout'
import { api, refreshSession, setSignedOutHandler, type User } from './lib/api'
import { useLiveEvents } from './lib/live'
import { Login } from './pages/Login'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const Devices = lazy(() => import('./pages/Devices'))
const Backups = lazy(() => import('./pages/Backups'))
const Timeline = lazy(() => import('./pages/Timeline'))
const Files = lazy(() => import('./pages/Files'))
const Gallery = lazy(() => import('./pages/Gallery'))
const Contacts = lazy(() => import('./pages/Contacts'))
const Messages = lazy(() => import('./pages/Messages'))
const Calls = lazy(() => import('./pages/Calls'))
const Apps = lazy(() => import('./pages/Apps'))
const Virtual = lazy(() => import('./pages/Virtual'))
const Restore = lazy(() => import('./pages/Restore'))
const Storage = lazy(() => import('./pages/Storage'))
const Schedules = lazy(() => import('./pages/Schedules'))
const Jobs = lazy(() => import('./pages/Jobs'))
const Notifications = lazy(() => import('./pages/Notifications'))
const Settings = lazy(() => import('./pages/Settings'))

export function App() {
  const client = useQueryClient()
  const [signedIn, setSignedIn] = useState<boolean | null>(null)
  const signedOut = useCallback(() => {
    client.clear()
    setSignedIn(false)
  }, [client])

  useEffect(() => {
    setSignedOutHandler(signedOut)
    void refreshSession().then(setSignedIn)
  }, [signedOut])

  if (signedIn === null) return null
  if (!signedIn) return <Login onSignedIn={() => setSignedIn(true)} />
  return <Workspace onSignedOut={signedOut} />
}

function Workspace({ onSignedOut }: { onSignedOut: () => void }) {
  const { data: user } = useQuery({ queryKey: ['me'], queryFn: () => api<User>('/auth/me') })
  useLiveEvents()
  if (!user) return null
  return (
    <Layout user={user} onSignedOut={onSignedOut}>
      <Suspense>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/devices" element={<Devices user={user} />} />
          <Route path="/backups" element={<Backups user={user} />} />
          <Route path="/timeline" element={<Timeline user={user} />} />
          <Route path="/files" element={<Files />} />
          <Route path="/gallery" element={<Gallery />} />
          <Route path="/contacts" element={<Contacts />} />
          <Route path="/messages" element={<Messages />} />
          <Route path="/calls" element={<Calls />} />
          <Route path="/apps" element={<Apps user={user} />} />
          <Route path="/virtual" element={<Virtual user={user} />} />
          <Route path="/restore" element={<Restore user={user} />} />
          <Route path="/storage" element={<Storage user={user} />} />
          <Route path="/schedules" element={<Schedules user={user} />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/settings" element={<Settings user={user} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </Layout>
  )
}
