// Aurora glass: light, violet to pink. Values come from the design reference
// docs/design/A · Aurora glass (light, violet–pink)-html.zip (Main.dc.html).
// It extends Neutral and changes only the palette, the faces, the radii and the
// glass surfaces; layout stays with the components.
import {defineTheme} from '@astryxdesign/core/theme';
import {neutralTheme} from '@astryxdesign/theme-neutral';

/** Aurora draws light mode only: the glass reads against a pale wash. */
export const colorModes = ['light'] as const;

const ink = '#1E1B3A';
const inkSoft = '#4A4766';
const violet = '#6D4AFF';
const violetDeep = '#5B3FD6';
const pink = '#D9477E';
const line = 'rgba(91, 63, 214, 0.12)';
const glass = 'rgba(255, 255, 255, 0.55)';
const glassEdge = 'rgba(255, 255, 255, 0.85)';
const glassShadow = '0 10px 30px rgba(76, 52, 170, 0.08)';

const sans = 'Plus Jakarta Sans';
const sansFallbacks = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

export const auroraTheme = defineTheme({
  name: 'aurora',
  extends: neutralTheme,

  typography: {
    scale: {base: 15, ratio: 1.2},
    body: {family: sans, fallbacks: sansFallbacks},
    heading: {family: sans, fallbacks: sansFallbacks, weights: {1: 'bold', 2: 'bold', 3: 'bold', 4: 'semibold'}},
    code: {family: 'JetBrains Mono', fallbacks: 'ui-monospace, "SF Mono", Menlo, monospace'},
  },

  // Springs: panels, menus and selections settle with a slight overshoot.
  // Exits and fades never overshoot, and Reduce Motion still wins.
  motion: {character: 'expressive'},

  // Hairline figures (the line drawings in the nav menus) read these.
  // The plate is opaque and matches the menu's featured panel it sits on.
  localTokens: {
    '--hairline-plate': '#F6F2FE',
    '--hairline-hi': violetDeep,
    '--hairline-edge': '#6E6A8F',
    '--hairline-mid': '#A39FC0',
    '--hairline-lo': '#D9D3EE',
    '--hairline-stroke': '0.9',
  },

  tokens: {
    '--color-accent': violet,
    '--color-accent-muted': 'rgba(109, 74, 255, 0.10)',
    '--color-text-accent': violetDeep,
    '--color-icon-accent': violetDeep,
    '--color-on-accent': '#FFFFFF',

    '--color-text-primary': ink,
    '--color-text-secondary': inkSoft,
    '--color-icon-primary': ink,
    '--color-icon-secondary': inkSoft,

    '--color-background-body': 'transparent', // the app-shell wash shows behind every page
    '--color-background-surface': glass,
    '--color-background-card': glass,
    '--color-background-muted': 'rgba(91, 63, 214, 0.06)',
    '--color-background-popover': '#FDFCFF',

    '--color-border': line,
    '--color-border-control': '#8C7DCF',
    '--color-border-emphasized': 'rgba(91, 63, 214, 0.30)',

    '--color-success': '#12A27E',
    '--color-success-muted': 'rgba(18, 162, 126, 0.14)',
    '--color-on-success-muted': '#0B6B53',
    '--color-text-success': '#0B6B53',
    '--color-warning': '#E08A1E',
    '--color-warning-muted': 'rgba(255, 214, 150, 0.6)',
    '--color-on-warning-muted': '#7A3A00',
    '--color-text-warning': '#7A3A00',
    '--color-text-orange': '#8A3A00',
    '--color-background-orange': 'rgba(255, 170, 90, 0.22)',
    '--color-text-green': '#0B6B53',
    '--color-background-green': 'rgba(18, 162, 126, 0.14)',
    '--color-text-purple': inkSoft,
    '--color-background-purple': 'rgba(91, 63, 214, 0.10)',
    '--color-text-pink': '#9E2457',
    '--color-background-pink': 'rgba(255, 226, 236, 0.8)',

    '--shadow-low': '0 2px 8px rgba(76, 52, 170, 0.08)',
    '--shadow-med': glassShadow,
    '--shadow-high': '0 20px 60px rgba(76, 52, 170, 0.10)',

    '--radius-inner': '0.5rem',
    '--radius-element': '0.875rem',
    '--radius-container': '1.375rem',
    '--radius-page': '1.75rem',
  },

  components: {
    // The page: three soft washes behind everything, as in the reference.
    'app-shell': {
      base: {
        background: [
          'radial-gradient(ellipse 60% 50% at 10% 0%, #E3D9FF 0%, transparent 70%)',
          'radial-gradient(ellipse 50% 45% at 95% 10%, #FFDCE8 0%, transparent 70%)',
          'radial-gradient(ellipse 60% 50% at 70% 100%, #D4F3EC 0%, transparent 70%)',
          'linear-gradient(160deg, #F7F3FF 0%, #FDF6F4 50%, #F1FAF8 100%)',
        ].join(', '),
        backgroundAttachment: 'fixed',
        minHeight: '100dvh', // short pages keep the wash to the bottom of the window
      },
    },
    'app-shell-header': {
      base: {backgroundColor: 'transparent', borderBottomColor: 'transparent', boxShadow: 'none'},
    },

    // The nav is a floating pane of glass.
    'top-nav': {
      base: {
        backgroundColor: 'rgba(255, 255, 255, 0.55)',
        backdropFilter: 'blur(20px)',
        border: '1px solid rgba(255, 255, 255, 0.8)',
        borderRadius: '20px',
        boxShadow: '0 8px 32px rgba(76, 52, 170, 0.08)',
      },
    },
    'top-nav-item': {
      base: {borderRadius: '12px', color: inkSoft},
      selected: {
        backgroundColor: 'rgba(255, 255, 255, 0.85)',
        color: ink,
        boxShadow: '0 2px 8px rgba(76, 52, 170, 0.08)',
      },
    },

    // Cards are glass panes: translucent, blurred, a white edge and a violet shadow.
    card: {
      base: {
        backgroundColor: glass,
        backdropFilter: 'blur(20px)',
        border: `1px solid ${glassEdge}`,
        borderRadius: '22px',
        boxShadow: glassShadow,
      },
      'variant:purple': {
        background: 'linear-gradient(140deg, rgba(255, 255, 255, 0.75), rgba(236, 228, 255, 0.55))',
        boxShadow: '0 12px 36px rgba(91, 63, 214, 0.14)',
      },
      'variant:pink': {
        background: 'linear-gradient(135deg, rgba(255, 226, 236, 0.8), rgba(236, 228, 255, 0.8))',
        border: '1px solid rgba(255, 255, 255, 0.9)',
        borderRadius: '18px',
        boxShadow: 'none',
      },
      // The brand mark beside the name.
      'variant:brand': {
        background: `linear-gradient(135deg, ${violet}, #FF7FAE)`,
        border: 'none',
        borderRadius: '8px',
        boxShadow: 'none',
      },
      'variant:muted': {
        backgroundColor: 'rgba(255, 255, 255, 0.7)',
        border: '1px solid rgba(255, 255, 255, 0.9)',
        borderRadius: '18px',
        boxShadow: 'none',
      },
    },

    // The one primary action carries the violet-to-pink fill.
    button: {
      base: {borderRadius: '14px'},
      'variant:primary': {
        // Ends on a deeper pink than the headline so white text keeps 4.5:1 across the fill.
        background: `linear-gradient(135deg, ${violetDeep}, #B8336A)`,
        color: '#FFFFFF',
        boxShadow: '0 8px 20px rgba(91, 63, 214, 0.28)',
      },
      'variant:secondary': {
        backgroundColor: 'rgba(255, 255, 255, 0.7)',
        border: '1px solid rgba(255, 255, 255, 0.95)',
        color: ink,
      },
    },

    // The hover menus: their triggers look like the plain nav links, and the
    // panel they open is the opaque popover surface, so the page does not show through.
    'top-nav-mega-menu': {base: {backgroundColor: 'transparent', borderRadius: '12px', color: inkSoft}},
    'top-nav-menu': {base: {backgroundColor: 'transparent', borderRadius: '12px', color: inkSoft}},
    'top-nav-mega-menu-featured-card': {
      base: {backgroundColor: '#F6F2FE', border: 'none', borderRadius: '18px'},
    },

    'text-input': {
      base: {
        backgroundColor: 'rgba(255, 255, 255, 0.75)',
        borderRadius: '14px',
      },
    },

    // The one big figure on a screen fades from ink through violet to pink.
    heading: {
      'type:display-1': {
        background: `linear-gradient(90deg, ${ink} 0%, ${violet} 60%, ${pink} 100%)`,
        backgroundClip: 'text',
        '--color-text-primary': 'transparent',
        letterSpacing: '-0.03em',
      },
    },

    table: {base: {backgroundColor: 'transparent'}},
    'table-header-cell': {base: {color: inkSoft, fontWeight: '400'}},
  },
});

export default auroraTheme;
