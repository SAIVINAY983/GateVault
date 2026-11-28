import React, { useEffect, useRef } from 'react';
import ChatMessage from './ChatMessage';
import TypingIndicator from './TypingIndicator';
import EmptyChatState from './EmptyChatState';

/**
 * Scrollable list of chat messages with auto-scroll, loading skeletons, and error retry banner.
 */
const ChatMessageList = ({
    messages = [],
    loadingMessages = false,
    generating = false,
    userRole = 'RESIDENT',
    onSelectPrompt,
    errorMessage = null,
    onRetry = null,
    lastFailedQuery = ''
}) => {
    const messagesEndRef = useRef(null);

    const scrollToBottom = (smooth = true) => {
        if (messagesEndRef.current) {
            messagesEndRef.current.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto' });
        }
    };

    useEffect(() => {
        scrollToBottom(true);
    }, [messages, generating, errorMessage]);

    if (loadingMessages) {
        return (
            <div className="flex-grow-1 p-4 overflow-auto d-flex flex-column gap-3">
                {[1, 2, 3].map((n) => (
                    <div key={n} className={`d-flex ${n % 2 === 0 ? 'justify-content-end' : 'justify-content-start'}`}>
                        <div
                            className="p-3 rounded-3 bg-light border placeholder-glow"
                            style={{ width: n % 2 === 0 ? '50%' : '65%', height: '80px' }}
                        >
                            <span className="placeholder col-7 d-block mb-2"></span>
                            <span className="placeholder col-4 d-block"></span>
                        </div>
                    </div>
                ))}
            </div>
        );
    }

    if (messages.length === 0 && !generating) {
        return (
            <div className="flex-grow-1 p-3 overflow-auto d-flex flex-column">
                <EmptyChatState userRole={userRole} onSelectPrompt={onSelectPrompt} />
            </div>
        );
    }

    return (
        <div className="flex-grow-1 p-3 p-md-4 overflow-auto d-flex flex-column">
            {messages.map((msg, idx) => (
                <ChatMessage key={msg.id || idx} message={msg} />
            ))}

            {generating && <TypingIndicator />}

            {errorMessage && (
                <div className="alert alert-danger d-flex align-items-center justify-content-between p-3 rounded-3 shadow-sm mb-3">
                    <div className="d-flex align-items-center gap-2">
                        <i className="bi bi-exclamation-octagon-fill fs-5 text-danger"></i>
                        <div>
                            <div className="fw-semibold small">{errorMessage}</div>
                            {lastFailedQuery && (
                                <div className="text-muted small mt-1">
                                    Last question: <em>"{lastFailedQuery}"</em>
                                </div>
                            )}
                        </div>
                    </div>
                    {onRetry && (
                        <button
                            type="button"
                            className="btn btn-outline-danger btn-sm d-flex align-items-center gap-1 ms-3 flex-shrink-0"
                            onClick={onRetry}
                        >
                            <i className="bi bi-arrow-clockwise"></i>
                            <span>Retry</span>
                        </button>
                    )}
                </div>
            )}

            <div ref={messagesEndRef} />
        </div>
    );
};

export default ChatMessageList;
