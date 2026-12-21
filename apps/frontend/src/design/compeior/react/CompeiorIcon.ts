import { createElement as h, type SVGProps } from 'react'

const paths = {
  "analyze": [
    {"d": "M3 16a9.8 9.8 0 1 1 18 0M6 19.5h12", "tone": "ink", "solid": false},
    {"d": " M10.4 11.1Q8.7 12.7 10.3 14.5Q12.1 16 13.65 14.2L18.2 7Z", "tone": "accent", "solid": true},
    {"d": "M6.1 11.7l.9.25M10.6 6.2l.25 1", "tone": "ink", "solid": false},
  ],
  "overview": [
    {"d": "M3 5Q3 3 5 3H12L9.7 12H3ZM3 15.5H9.5V21H5Q3 21 3 19ZM13 12H21V19Q21 21 19 21H13Z", "tone": "ink", "solid": false},
    {"d": "M15 3H19Q21 3 21 5V9H13.5Z", "tone": "accent", "solid": true},
  ],
  "watchlist": [
    {"d": "M1.8 12Q5.5 4.7 12 4.7T22.2 12Q18.5 19.3 12 19.3T1.8 12Z", "tone": "ink", "solid": false},
    {"d": "M15 9.1A4.2 4.2 0 1 0 16.1 12L12 12Z", "tone": "accent", "solid": true},
  ],
  "find-pages": [
    {"d": "M8.7 20H5Q3 20 3 18V6Q3 4 5 4H17Q19 4 19 6V7M3 8H12", "tone": "ink", "solid": false},
    {"d": "M18.9 14.2A4.3 4.3 0 1 1 10.3 14.2A4.3 4.3 0 1 1 18.9 14.2ZM17.7 17.3L21.4 21", "tone": "accent", "solid": false},
  ],
  "change-feed": [
    {"d": "M3 6H13M3 12H9M3 18H11", "tone": "ink", "solid": false},
    {"d": "M9 12L13 8.5L16.5 14L21.3 6M17.6 6H21.3V9.9", "tone": "accent", "solid": false},
    {"d": "M15.0 14a1.5 1.5 0 1 1 3.0 0a1.5 1.5 0 1 1 -3.0 0Z", "tone": "accent", "solid": true},
  ],
  "weekly-brief": [
    {"d": "M17.6 18.2V4H3V18.2Q3 21 6 21H18.9Q21 21 21 18.3V9M6.8 16.5H13.5", "tone": "ink", "solid": false},
    {"d": "M6.6 7.5H14L12.3 13H6.6Z", "tone": "accent", "solid": true},
  ],
  "saved": [
    {"d": "M16.9 3H7.1Q5 3 5 5V21L12 16.3L19 21V5Q19 3 16.9 3Z", "tone": "ink", "solid": false},
    {"d": "M8.1 6.4H16.1L14.3 10.4H8.1Z", "tone": "accent", "solid": true},
  ],
  "settings": [
    {"d": "M3 6H12M19 6H21M3 12H5M12 12H21M3 18H12M19 18H21", "tone": "ink", "solid": false},
    {"d": "M13.05 6a2.45 2.45 0 1 1 4.9 0a2.45 2.45 0 1 1 -4.9 0Z", "tone": "ink", "solid": false},
    {"d": "M5.5 12a3 3 0 1 1 6 0a3 3 0 1 1 -6 0Z", "tone": "accent", "solid": true},
    {"d": "M13.05 18a2.45 2.45 0 1 1 4.9 0a2.45 2.45 0 1 1 -4.9 0Z", "tone": "ink", "solid": false},
  ],
  "competitors": [
    {"d": "M2.8 20V8L10.5 4V20M6.5 11V12M6.5 15V16M2 20H22", "tone": "ink", "solid": false},
    {"d": "M13.5 6.6L21 3V18H13.5ZM16.2 9V11H18.5V9ZM16.2 13V15H18.5V13Z", "tone": "accent", "solid": true},
  ],
  "alerts": [
    {"d": "M18 9.5V12.5L20.5 17H3.5L6 12.5V9Q6 4 11.5 4M9.5 20Q12 22.5 14.5 20", "tone": "ink", "solid": false},
    {"d": "M14.3 5a3.2 3.2 0 1 1 6.4 0a3.2 3.2 0 1 1 -6.4 0Z", "tone": "accent", "solid": true},
  ],
  "team": [
    {"d": "M13.2 7.5A3.8 3.8 0 1 1 5.6 7.5A3.8 3.8 0 1 1 13.2 7.5ZM2.5 20Q2.5 14.5 9.4 14.5T16.3 20Z", "tone": "ink", "solid": false},
    {"d": "M16.5 4Q21.9 7.5 16.5 11M18.4 14.7Q22 16 22 20", "tone": "accent", "solid": false},
  ],
  "usage": [
    {"d": "M20.6 13.7A8.9 8.9 0 1 1 10 3.3V13.7Z", "tone": "ink", "solid": false},
    {"d": "M13 1.8A9.2 9.2 0 0 1 22 11H13Z", "tone": "accent", "solid": true},
  ],
  "billing": [
    {"d": "M4.5 4.5H19.5Q22 4.5 22 7V17Q22 19.5 19.5 19.5H4.5Q2 19.5 2 17V7Q2 4.5 4.5 4.5ZM2 9H22", "tone": "ink", "solid": false},
    {"d": "M5 12.5H12L10.6 16H5Z", "tone": "accent", "solid": true},
  ],
  "audit": [
    {"d": "M19 11V5Q19 3 17 3H6Q4 3 4 5V19Q4 21 6 21H12M8 8H15M8 12H12", "tone": "ink", "solid": false},
    {"d": "M14 17L16.6 19.6L22 13.5", "tone": "accent", "solid": false},
  ],
  "history": [
    {"d": "M3.5 9.2A9 9 0 1 1 4 16M3 4.5V9.5H8", "tone": "ink", "solid": false},
    {"d": "M12 7.2V12L15.4 14.4", "tone": "accent", "solid": false},
  ],
  "evidence": [
    {"d": "M4 8V5Q4 3 6 3H9M15 3H18Q20 3 20 5V8M20 16V19Q20 21 18 21H15M9 21H6Q4 21 4 19V16", "tone": "ink", "solid": false},
    {"d": "M7 8H11L9.5 12H11V16H7ZM13 8H17L15.5 12H17V16H13Z", "tone": "accent", "solid": true},
  ],
  "pricing": [
    {"d": "M3 4Q3 3 4 3H12L21.5 12.5L12.5 21.5L3 12Z", "tone": "ink", "solid": false},
    {"d": "M5.95 8a2.05 2.05 0 1 1 4.1 0a2.05 2.05 0 1 1 -4.1 0Z", "tone": "accent", "solid": true},
  ],
  "compare": [
    {"d": "M3 7H16M7 17H21M7 13L3 17L7 21", "tone": "ink", "solid": false},
    {"d": "M16 3L21 7L16 11", "tone": "accent", "solid": false},
  ],
  "filter": [
    {"d": "M2.5 4H21.5L14 12.5V19L10 21V12.5Z", "tone": "ink", "solid": false},
    {"d": "M9 7.8H15", "tone": "accent", "solid": false},
  ],
  "search": [
    {"d": "M17.6 10.4A7.2 7.2 0 1 1 3.2 10.4A7.2 7.2 0 1 1 17.6 10.4Z", "tone": "ink", "solid": false},
    {"d": "M16 16L21.5 21.5", "tone": "accent", "solid": false},
  ],
  "invite": [
    {"d": "M12.5 8A4 4 0 1 1 4.5 8A4 4 0 1 1 12.5 8ZM2 20Q2 15 8.5 15T15 20", "tone": "ink", "solid": false},
    {"d": "M18.6 7.5V14.5M15.1 11H22.1", "tone": "accent", "solid": false},
  ],
  "workspace": [
    {"d": "M2.5 8L12 3L21.5 8L12 13ZM3 16.4L12 21L21 16.4", "tone": "ink", "solid": false},
    {"d": "M3 12.3L12 17L21 12.3", "tone": "accent", "solid": false},
  ],
  "security": [
    {"d": "M12 2.4L20 5.5V11Q20 18 12 21.6Q4 18 4 11V5.5Z", "tone": "ink", "solid": false},
    {"d": "M8.6 11.5L10.8 13.7L15.6 8.8", "tone": "accent", "solid": false},
  ],
  "sources": [
    {"d": "M20 6C20 11 4 11 4 6S20 1 20 6ZM4 6V18C4 22.5 20 22.5 20 18V6", "tone": "ink", "solid": false},
    {"d": "M7 13Q12 15 17 13", "tone": "accent", "solid": false},
  ],
  "queue": [
    {"d": "M3 4H21V10H3ZM3 14H21V20H3Z", "tone": "ink", "solid": false},
    {"d": "M5.65 7a1.35 1.35 0 1 1 2.7 0a1.35 1.35 0 1 1 -2.7 0Z", "tone": "accent", "solid": true},
    {"d": "M5.65 17a1.35 1.35 0 1 1 2.7 0a1.35 1.35 0 1 1 -2.7 0Z", "tone": "accent", "solid": true},
  ],
  "costs": [
    {"d": "M3 20H21M5 16V12M10 16V7M15 16V10", "tone": "ink", "solid": false},
    {"d": "M18 4H22L21 16H18Z", "tone": "accent", "solid": true},
  ],
  "staff": [
    {"d": "M4 5Q4 3 6 3H18Q20 3 20 5V19Q20 21 18 21H6Q4 21 4 19ZM10 6H14", "tone": "ink", "solid": false},
    {"d": "M9.45 11a2.55 2.55 0 1 1 5.1 0a2.55 2.55 0 1 1 -5.1 0Z", "tone": "accent", "solid": true},
    {"d": "M8 17Q12 13 16 17", "tone": "accent", "solid": false},
  ],
  "export": [
    {"d": "M3 15V18Q3 21 6 21H18Q21 21 21 18V15", "tone": "ink", "solid": false},
    {"d": "M12 3V15M7.6 10.6L12 15L16.4 10.6", "tone": "accent", "solid": false},
  ],
  "pause": [
    {"d": "M21.6 12A9.6 9.6 0 1 1 2.4 12A9.6 9.6 0 1 1 21.6 12Z", "tone": "ink", "solid": false},
    {"d": "M8 8H11V16H8ZM13 8H16V16H13Z", "tone": "accent", "solid": true},
  ],
  "resume": [
    {"d": "M21.6 12A9.6 9.6 0 1 1 2.4 12A9.6 9.6 0 1 1 21.6 12Z", "tone": "ink", "solid": false},
    {"d": "M9 7L17 12L9 17Z", "tone": "accent", "solid": true},
  ],
  "confirmed": [
    {"d": "M20.8 10.5A9 9 0 1 1 15.3 3.6", "tone": "ink", "solid": false},
    {"d": "M7.7 11.5L11 14.8L21 4.8", "tone": "accent", "solid": false},
  ],
  "attention": [
    {"d": "M10.7 4Q12 1.7 13.3 4L22 19Q22.5 20.7 20.5 20.7H3.5Q1.5 20.7 2 19Z", "tone": "ink", "solid": false},
    {"d": "M12 9V13", "tone": "accent", "solid": false},
    {"d": "M10.78 16.9a1.22 1.22 0 1 1 2.44 0a1.22 1.22 0 1 1 -2.44 0Z", "tone": "accent", "solid": true},
  ],

} as const

export type CompeiorIconName = keyof typeof paths
export type CompeiorIconProps = Omit<SVGProps<SVGSVGElement>, 'name' | 'children' | 'title'> & {
  name: CompeiorIconName
  size?: number | string
  accent?: string
  mono?: boolean
  label?: string
}

/** Decorative by default. For an icon button, give the button its own accessible name. */
export function CompeiorIcon({ name, size = 22, accent = 'var(--cp-accent, #2358df)', mono, label, ...props }: CompeiorIconProps) {
  return h('svg', {
    width: size, height: size, viewBox: '0 0 24 24', focusable: false,
    role: label ? 'img' : undefined, 'aria-label': label,
    'aria-hidden': label ? undefined : true, ...props,
  }, paths[name].map(({d, tone, solid}, i) => {
    const color = tone === 'accent' && !mono ? accent : 'currentColor'
    return h('path', {key:i, d, fill:solid ? color : 'none', fillRule:'evenodd',
      stroke:solid ? 'none' : color, strokeWidth:1.85, strokeLinecap:'round', strokeLinejoin:'round'})
  }))
}
