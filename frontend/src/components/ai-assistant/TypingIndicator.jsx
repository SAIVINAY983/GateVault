import React from 'react';

/**
 * Animated typing / response generation indicator for the AI assistant.
 */
const TypingIndicator = () => {
    return (
        <div className="d-flex align-items-start gap-3 mb-4">
            <div
                className="rounded-circle d-flex align-items-center justify-content-center text-white flex-shrink-0"
                style={{
                    width: '36px',
                    height: '36px',
                    background: 'linear-gradient(135deg, #0f172a 0%, #2563eb 100%)',
                    boxShadow: '0 2px 4px rgba(37,99,235,0.2)'
                }}
            >
                <i className="bi bi-robot" style={{ fontSize: '1.1rem' }}></i>
            </div>
            <div
                className="bg-white border rounded-3 px-3 py-2 shadow-sm d-flex align-items-center gap-2"
                style={{ maxWidth: '85%' }}
            >
                <span className="small text-secondary fw-medium">Searching knowledge & formulating answer</span>
                <span className="d-inline-flex align-items-center gap-1 ms-1">
                    <span
                        className="spinner-grow spinner-grow-sm text-primary"
                        role="status"
                        style={{ width: '0.45rem', height: '0.45rem', animationDuration: '0.8s' }}
                    ></span>
                    <span
                        className="spinner-grow spinner-grow-sm text-primary"
                        role="status"
                        style={{ width: '0.45rem', height: '0.45rem', animationDuration: '1.0s' }}
                    ></span>
                    <span
                        className="spinner-grow spinner-grow-sm text-primary"
                        role="status"
                        style={{ width: '0.45rem', height: '0.45rem', animationDuration: '1.2s' }}
                    ></span>
                </span>
            </div>
        </div>
    );
};

export default TypingIndicator;
