import React from 'react';
import { createRoot } from 'react-dom/client';
import { LiveMonitor } from './LiveMonitor.jsx';
import './styles.css';

createRoot(document.getElementById('root')).render(<LiveMonitor />);
