/**
 * Express server for Power BI Multi-Tenant Frontend
 * Serves static HTML and proxies API requests to FastAPI backend
 */
const express = require('express');
const { createProxyMiddleware } = require('http-proxy-middleware');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;
const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

// Serve static files from public folder
app.use(express.static(path.join(__dirname, 'public')));

// Proxy API requests to FastAPI backend
app.use('/api', createProxyMiddleware({
    target: BACKEND_URL,
    changeOrigin: true,
    pathRewrite: {
        '^/api': '/api'  // Keep /api prefix
    },
    onError: (err, req, res) => {
        console.error('Proxy error:', err.message);
        res.status(502).json({ 
            error: 'Backend unavailable', 
            message: 'Make sure the FastAPI backend is running on ' + BACKEND_URL 
        });
    }
}));

// Serve index.html for root
app.get('/', (req, res) => {
    res.sendFile(path.join(__dirname, 'public', 'index.html'));
});

// Start server
app.listen(PORT, () => {
    console.log(`
╔════════════════════════════════════════════════════════════╗
║     Power BI Multi-Tenant Embedding Demo                   ║
╠════════════════════════════════════════════════════════════╣
║  Frontend running at:  http://localhost:${PORT}               ║
║  Backend expected at:  ${BACKEND_URL}                  ║
╚════════════════════════════════════════════════════════════╝
    `);
});
