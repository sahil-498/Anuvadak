/** Static architectural schematic state (no continuous infinite scan loop). */
export function startBlueprint(_gsap: unknown, root: HTMLElement) {
  const bar = root.querySelector<HTMLElement>('.prog-fill')
  if (bar) bar.style.width = '68%'
  return () => {}
}
