import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import {Theme} from '@astryxdesign/core/theme';
import {auroraTheme} from './themes/aurora/aurora';
import './globals.css';
import './themes/aurora/aurora.css';
import {App} from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Theme theme={auroraTheme} mode="light">
      <App />
    </Theme>
  </StrictMode>,
);
