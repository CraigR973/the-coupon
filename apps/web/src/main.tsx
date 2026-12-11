import React from 'react';
import ReactDOM from 'react-dom/client';
import './index.css';
import { App } from './App';
import { markAppleStandalone } from './lib/appleStandalone';

// Before the first paint: an installed iPhone app keeps its top bar below iOS's blur.
markAppleStandalone();

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
