'use client'

import { Fragment, useEffect, type ReactNode } from 'react'
import { useSearchParams } from "next/navigation"
import { activeWorkspaceId, workspaceIdOf } from "@/lib/workspace-scope"
import { resetReadingTurnState } from '@/lib/reading-turn-state'


function useActiveWorkspaceId(): string {
  return workspaceIdOf(useSearchParams()) ?? activeWorkspaceId()
}

function ScopeLifetime({ children }: { children: ReactNode }) {
  useEffect(() => () => {
    resetReadingTurnState()
  }, [])
  return children
}

/** Reset content state even for query-only navigation and browser back/forward. */
export function WorkspaceRuntimeBoundary({ children }: { children: ReactNode }) {
  const workspaceId = useActiveWorkspaceId()
  return <Fragment key={workspaceId}><ScopeLifetime>{children}</ScopeLifetime></Fragment>
}
