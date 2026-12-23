import React from 'react';
import ReactDOM from 'react-dom/client';
import { CSPProvider } from '@base-ui/react/csp-provider';
import App from './App';
import { AppToastProvider } from './components/ui/Toast';
import { TooltipProvider } from './components/ui/Tooltip';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <CSPProvider disableStyleElements>
      <TooltipProvider>
        <AppToastProvider>
          <App />
        </AppToastProvider>
      </TooltipProvider>
    </CSPProvider>
  </React.StrictMode>
);
