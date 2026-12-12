import { PageCustomizationProvider } from "@/context/PageCustomizationContext";
import { CapabilityAccessProvider } from "@/components/access/CapabilityAccessContext";
import CapabilityGate from "@/components/access/CapabilityGate";
import { ChatRuntimeProvider } from "@/features/chat";
import { ReadingProvider } from "@/context/ReadingContext";
import { Suspense } from "react";
import { WorkspaceRuntimeBoundary } from "@/components/workspaces/WorkspaceRuntimeBoundary";

// Mastery-only. Every route in this group is a mastery page, and the mastery
// pages are the whole product on this branch, so the group no longer mounts
// AppShell. There is no second surface to navigate to, and the redesign gives
// each page its own header plus the full window width.
//
// The provider stack is unchanged. The calendar runtime and the settings return
// tracker were removed with their features; the shared chat viewer contexts
// stay because AssistantResponse reads them even on a mastery turn, and the
// sidebar's conversation list went with the sidebar.
export default function WorkspaceLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <CapabilityAccessProvider>
      <PageCustomizationProvider>
        <Suspense>
          <WorkspaceRuntimeBoundary>
            {/* Mastery-only: no task-board runtime (it polls a deleted API). */}
            <ChatRuntimeProvider>
              <ReadingProvider>
                {/* dvh, not vh: iOS Safari's 100vh includes the retracted
                    address bar, so a vh-sized shell pushes the composer under
                    it. flex-col because the gate's notice is a sibling of the
                    page, not a child that can shrink to fit. */}
                <div className="flex h-dvh min-w-0 flex-col overflow-hidden bg-[var(--background)]">
                  <CapabilityGate>{children}</CapabilityGate>
                </div>
              </ReadingProvider>
            </ChatRuntimeProvider>
          </WorkspaceRuntimeBoundary>
        </Suspense>
      </PageCustomizationProvider>
    </CapabilityAccessProvider>
  );
}
