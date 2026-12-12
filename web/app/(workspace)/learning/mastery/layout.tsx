import "@/components/space/learning/mastery-theme.css";
// The redesign's own stylesheet, generated from the mockup by
// scripts/build_mastery_ui_css.py. Every rule in it is scoped under
// .mastery-ui, so it cannot reach any other route.
import "@/components/space/learning/mastery-ui.css";
// The few rules the mockup cannot express; the file says why for each.
import "@/components/space/learning/mastery-ui-app.css";

/**
 * The mastery surface.
 *
 * `mastery-ui` is the scope the generated mockup stylesheet hangs off. It
 * carries the redesign's own tokens — paper, ink, the one blue, the rust
 * primary — and it is set here rather than on the document so the rest of the
 * app keeps the product palette.
 */
export default function MasteryLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="mastery-ui flex h-full min-h-0 w-full min-w-0 flex-col bg-[var(--bg)] text-[var(--ink)]">
      {children}
    </div>
  );
}
