import { createElement as h, type ElementType } from 'react'
import { CompeiorIcon, type CompeiorIconName } from './CompeiorIcon'

export type NavGroup = {
  heading: string
  items: ReadonlyArray<{ icon: CompeiorIconName; label: string; href: string; active: boolean }>
}

export function CompeiorNav({groups, link: Link = 'a', theme = 'light', logoSrc, homeHref, name = 'Primary'}: {
  groups: ReadonlyArray<NavGroup>
  link?: ElementType
  theme?: 'light' | 'dark'
  logoSrc: string
  homeHref: string
  name?: string
}) {
  return h('nav', {className:'cp-ui cp-nav', 'aria-label':name, 'data-theme':theme},
    h(Link, {href:homeHref, className:'cp-home'},
      h('img',{src:logoSrc, alt:'compeior', width:184, height:34})),
    ...groups.filter(g=>g.items.length).map(g=>h('section', {key:g.heading, 'aria-label':g.heading},
      h('p',{className:'cp-caption'},g.heading),
      ...g.items.map(item=>h(Link,{key:item.href,href:item.href,className:'cp-item',
          'aria-current':item.active ? 'page' : undefined},
        h(CompeiorIcon,{name:item.icon}),h('span',null,item.label)))
    ))
  )
}
