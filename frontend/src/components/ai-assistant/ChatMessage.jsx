import React, { useState } from 'react';
import SourceCitations from './SourceCitations';

/**
 * Individual chat message bubble with distinct styling for USER and ASSISTANT.
 * Displays grounding verification badges, citations, copy action, and timestamps.
 */
const ChatMessage = ({ message }) => {
    const isUser = message.sender_type === 'USER';
    const [copied, setCopied] = useState(false);

    const handleCopy = () => {
        if (!message.content) return;
        navigator.clipboard.writeText(message.content);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
    };

    const formatTimestamp = (isoDate) => {
        if (!isoDate) return '';
        try {
            const date = new Date(isoDate);
            return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        } catch {
            return '';
        }
    };

    if (isUser) {
        return (
            <div className="d-flex justify-content-end mb-4">
                <div className="d-flex align-items-start gap-2" style={{ maxWidth: '82%' }}>
                    <div className="d-flex flex-column align-items-end">
                        <div
                            className="p-3 text-white rounded-3 shadow-sm"
                            style={{
                                background: 'linear-gradient(135deg, #1e3a8a 0%, #2563eb 100%)',
                                borderRadius: '1rem 1rem 0.25rem 1rem',
                                wordBreak: 'break-word',
                                whiteSpace: 'pre-wrap',
                                fontSize: '0.925rem',
                                lineHeight: '1.5'
                            }}
                        >
                            {message.content}
                        </div>
                        {message.created_at && (
                            <span className="text-muted mt-1 px-1" style={{ fontSize: '0.7rem' }}>
                                {formatTimestamp(message.created_at)}
                            </span>
                        )}
                    </div>
                    <div
                        className="rounded-circle d-flex align-items-center justify-content-center text-white flex-shrink-0"
                        style={{
                            width: '32px',
                            height: '32px',
                            backgroundColor: '#1e3a8a',
                            fontSize: '0.85rem'
                        }}
                    >
                        <i className="bi bi-person-fill"></i>
                    </div>
                </div>
            </div>
        );
    }

    // ASSISTANT message
    return (
        <div className="d-flex justify-content-start mb-4">
            <div className="d-flex align-items-start gap-3" style={{ maxWidth: '88%' }}>
                <div
                    className="rounded-circle d-flex align-items-center justify-content-center text-white flex-shrink-0"
                    style={{
                        width: '36px',
                        height: '36px',
                        background: 'linear-gradient(135deg, #0f172a 0%, #2563eb 100%)',
                        boxShadow: '0 2px 6px rgba(37,99,235,0.25)'
                    }}
                >
                    <i className="bi bi-robot" style={{ fontSize: '1.1rem' }}></i>
                </div>

                <div className="d-flex flex-column flex-grow-1" style={{ minWidth: 0 }}>
                    <div className="bg-white border rounded-3 p-3 shadow-sm position-relative">
                        {/* Grounding & Verification Badge */}
                        <div className="d-flex align-items-center justify-content-between mb-2">
                            <div className="d-flex align-items-center gap-2 flex-wrap">
                                {message.grounded && (
                                    <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25 d-flex align-items-center gap-1 py-1 px-2" style={{ fontSize: '0.75rem' }}>
                                        <i className="bi bi-shield-check"></i>
                                        <span>Verified with GateVault Knowledge</span>
                                    </span>
                                )}
                                {message.insufficient_context && (
                                    <span className="badge bg-warning bg-opacity-10 text-warning-emphasis border border-warning border-opacity-50 d-flex align-items-center gap-1 py-1 px-2" style={{ fontSize: '0.75rem' }}>
                                        <i className="bi bi-info-circle"></i>
                                        <span>Insufficient Documentation</span>
                                    </span>
                                )}
                                {message.model_name && (
                                    <span className="badge bg-light text-secondary border px-1 py-0" style={{ fontSize: '0.65rem' }}>
                                        {message.model_name}
                                    </span>
                                )}
                            </div>

                            <button
                                type="button"
                                className="btn btn-link btn-sm text-secondary p-0 text-decoration-none"
                                onClick={handleCopy}
                                title="Copy answer"
                                style={{ fontSize: '0.8rem' }}
                            >
                                <i className={`bi ${copied ? 'bi-check2 text-success' : 'bi-clipboard'}`}></i>
                                <span className="ms-1" style={{ fontSize: '0.75rem' }}>{copied ? 'Copied' : ''}</span>
                            </button>
                        </div>

                        {/* Insufficient Context Warning Banner */}
                        {message.insufficient_context && (
                            <div className="alert alert-warning py-2 px-3 small d-flex align-items-center mb-3 rounded-2 border-warning border-opacity-50" style={{ fontSize: '0.825rem' }}>
                                <i className="bi bi-exclamation-triangle-fill text-warning me-2 fs-6"></i>
                                <span>The knowledge base does not contain sufficient verified policies or records for this question.</span>
                            </div>
                        )}

                        {/* Message Content */}
                        <div
                            className="text-dark"
                            style={{
                                wordBreak: 'break-word',
                                whiteSpace: 'pre-wrap',
                                fontSize: '0.925rem',
                                lineHeight: '1.6'
                            }}
                        >
                            {message.content}
                        </div>

                        {/* Citations */}
                        {message.sources && message.sources.length > 0 && (
                            <SourceCitations sources={message.sources} />
                        )}
                    </div>

                    {message.created_at && (
                        <span className="text-muted mt-1 px-1" style={{ fontSize: '0.7rem' }}>
                            {formatTimestamp(message.created_at)}
                        </span>
                    )}
                </div>
            </div>
        </div>
    );
};

export default ChatMessage;
