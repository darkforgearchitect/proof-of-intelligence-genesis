import React from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
const layers=[['Python','Learning, research, memory'],['Rust','Deterministic receipts'],['Go','Read-only health service'],['PostgreSQL','Append-only event schema'],['Cirq / QASM','Quantum simulation'],['Yul / Huff','EVM fixtures'],['NASM','Assembly example']];
function App(){return <main><header><small>D4RKF0RGE / PROOF OF INTELLIGENCE</small><h1>Polyglot Genesis Console</h1><p>Integration readiness overview. This is a static development preview, not live agent telemetry.</p></header><section aria-label="Technology components">{layers.map(([name,description])=><article key={name}><strong>{name}</strong><p>{description}</p><span>Reference component</span></article>)}</section><footer>Owner-governed research • No autonomous deployment</footer></main>}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
