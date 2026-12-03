/** Kept independent of React so timeline setup and cleanup can be verified. */
export function startBlueprint(gsap: {timeline: (options: {repeat:number}) => {to: (...args: any[]) => any; kill: () => void}}, root: HTMLElement) {
 const line = root.querySelector('.af-blueprint-scan')
 const links = root.querySelectorAll('.af-blueprint-glow')
 const timeline = gsap.timeline({repeat:-1})
 timeline.to(line, {y:112, duration:2.4, ease:'none'}).to(line, {y:0, duration:2.4, ease:'none'})
 timeline.to(links, {opacity:.85, stagger:.28, duration:.6, yoyo:true, repeat:1, ease:'sine.inOut'}, 0)
 return () => timeline.kill()
}
