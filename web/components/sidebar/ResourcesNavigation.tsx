'use client'
import { useTranslation } from 'react-i18next'
import { NavigationRow, Section } from './NavigationPrimitives'
import {
  DASHBOARD_GROUPS,
  PERSONALIZATION_GROUPS,
  visibleGroups,
  type DashboardGroup,
} from '@/components/space/dashboard-groups'
import { useCapabilityFilter } from '@/features/capabilities/useCapabilityCatalog'
import { navVisibleUnderPolicy } from './nav-entries'

function Shelf({ groups, titled }: { groups: DashboardGroup[]; titled: boolean }) {
  const { t, i18n } = useTranslation()
  const available = useCapabilityFilter()
  const zh = i18n.language.startsWith('zh')
  return visibleGroups(groups, available).map(group => {
    const rows = group.items.map(row => (
      <NavigationRow key={row.key} href={row.href} label={t(row.title.en)} icon={row.icon} />
    ))
    return titled ? (
      <Section key={group.label.en} title={t(group.label.en)}>
        {rows}
      </Section>
    ) : (
      <div key={group.label.en} className="dt-navigation-section">
        {rows}
      </div>
    )
  })
}

/** The workspace's materials. Empty on mastery-only: every shelf route
 *  was deleted with its surface (LEAR-144), so no row may link to it. */
export function ResourcesNavigation() {
  return (
    <>
      <Shelf groups={DASHBOARD_GROUPS} titled />
    </>
  )
}

/** What travels with the account into every workspace. Empty on
 *  mastery-only for the same reason as the resources shelf (LEAR-144). */
export function PersonalizationNavigation({ allowedSurfaces }: { allowedSurfaces: readonly string[] | null }) {
  const groups = PERSONALIZATION_GROUPS.map(group => ({
    ...group,
    items: group.items.filter(item => item.href !== '/agents' || navVisibleUnderPolicy(item.href, allowedSurfaces)),
  }))
  return (
    <>
      <Shelf groups={groups} titled={false} />
    </>
  )
}
