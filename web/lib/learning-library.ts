import { apiFetch, apiUrl } from '@/lib/api'

export interface LearningOrigin {
  content_workspace_id?: string
  content_workspace_name?: string
}
export const libraryItemKey = (row: LearningOrigin, id: string | number) =>
  JSON.stringify([row.content_workspace_id ?? '', id])

export async function learningLibrary<T extends LearningOrigin>(kind: string) {
  // Mastery-only: the dashboard library was removed with the other surfaces.
  // The mastery router already exposes the full topic records this page needs.
  if (kind === 'mastery') {
    const response = await apiFetch(apiUrl('/api/mastery-paths/topics'), { cache: 'no-store' })
    if (!response.ok) throw new Error(`Could not load learning library (${response.status})`)
    const result = await response.json() as { topics: T[] }
    return { items: result.topics, unavailable_workspaces: [], can_create: true }
  }
  const response = await apiFetch(apiUrl(`/api/dashboard/learning-library/${kind}`), { cache: 'no-store' })
  if (!response.ok) throw new Error(`Could not load learning library (${response.status})`)
  return await response.json() as { items: T[]; unavailable_workspaces: string[]; can_create: boolean }
}
