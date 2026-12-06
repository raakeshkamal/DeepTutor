'use client'

import { useCallback, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { InstanceCrumb, type CrumbItem } from '@/components/layout/LocationCrumbs'
import { PageBarSlot } from '@/components/layout/PageChrome'
import { learningLibrary } from '@/lib/learning-library'
import { fetchMasteryTopicIndex } from '@/lib/learning-api'
import { fetchReadingCollectionIndex } from '@/lib/reading-workspace-api'
import { listKnowledgeBases } from '@/features/knowledge/api/catalog'
import { listPartners } from '@/lib/partners-api'
import { knowledgeBaseRoute } from '@/lib/resource-routes'
import {
  BOOKS_HOME,
  MASTERY_HOME,
  READING_HOME,
  bookRoute,
  masteryTopicRoute,
  readingFolderRoute,
} from '@/lib/learning-routes'
import type { Book } from '@/lib/book-types'

/**
 * The instance crumb of each kind of record, handed up into the page bar:
 * 「feature / this one」, opening onto the others of its kind. Each lists
 * what the feature's own page lists, so the two never disagree.
 */

type CrumbProps = {
  id: string
  label: string
  onRename?: () => void
  /** Render the crumb itself, for a page composing a longer path in its slot. */
  bare?: boolean
}

function inBar(bare: boolean | undefined, crumb: ReactNode) {
  return bare ? crumb : <PageBarSlot name="instance">{crumb}</PageBarSlot>
}

export function MasteryPathCrumb({ id, label, onRename, bare }: CrumbProps) {
  const { t } = useTranslation()
  const load = useCallback(
    async (): Promise<CrumbItem[]> =>
      (await fetchMasteryTopicIndex()).map(topic => ({
        id: topic.path_id,
        label: `${topic.emoji ? `${topic.emoji} ` : ''}${topic.name || topic.path_id}`,
        href: masteryTopicRoute(topic.path_id),
      })),
    []
  )
  return inBar(
    bare,
    <InstanceCrumb
      label={label}
      menuLabel={t('Mastery Path')}
      currentId={id}
      load={load}
      onRename={onRename}
      all={{ label: t('All paths'), href: MASTERY_HOME }}
    />
  )
}
