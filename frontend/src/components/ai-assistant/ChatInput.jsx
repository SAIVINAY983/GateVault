import React, { useState, useRef, useEffect } from 'react';

/**
 * Responsive message input with auto-resize textarea, character count, Enter to send, and Shift+Enter newline.
 */
const ChatInput = ({
    onSendMessage,
    disabled = false,
    isArchived = false,
    initialValue = ''
}) => {
    const [text, setText] = useState(initialValue);
    const textareaRef = useRef(null);
    const maxLength = 1000;

    useEffect(() => {
        if (initialValue) {
            setText(initialValue);
        }
    }, [initialValue]);

    useEffect(() => {
        // Auto-resize textarea height
        if (textareaRef.current) {
            textareaRef.current.style.height = 'auto';
            textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
        }
    }, [text]);

    const handleSubmit = (e) => {
        if (e) e.preventDefault();
        const trimmed = text.trim();
        if (!trimmed || disabled || isArchived || trimmed.length > maxLength) return;

        onSendMessage(trimmed);
        setText('');
        if (textareaRef.current) {
            textareaRef.current.style.height = 'auto';
        }
    };

    const handleKeyDown = (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSubmit();
        }
    };

    if (isArchived) {
        return (
            <div className="border-top bg-light p-3 text-center text-secondary small d-flex align-items-center justify-content-center gap-2">
                <i className="bi bi-archive-fill text-muted"></i>
                <span>This conversation is archived and read-only. Create a new chat to continue asking questions.</span>
            </div>
        );
    }

    const charCount = text.length;
    const isOverLimit = charCount > maxLength;
    const canSend = text.trim().length > 0 && !disabled && !isOverLimit;

    return (
        <div className="border-top bg-white p-3 shadow-sm">
            <form onSubmit={handleSubmit} className="d-flex flex-column gap-2">
                <div className="position-relative d-flex align-items-end gap-2 bg-light rounded-3 border p-2 focus-within-shadow">
                    <textarea
                        ref={textareaRef}
                        className="form-control border-0 bg-transparent p-1 shadow-none"
                        placeholder="Ask a question about parcel pickups, policies, or procedures... (Press Enter to send)"
                        value={text}
                        onChange={(e) => setText(e.target.value)}
                        onKeyDown={handleKeyDown}
                        disabled={disabled}
                        rows={1}
                        style={{
                            resize: 'none',
                            minHeight: '38px',
                            maxHeight: '160px',
                            fontSize: '0.925rem',
                            lineHeight: '1.4'
                        }}
                    />

                    <button
                        type="submit"
                        className="btn btn-primary rounded-circle d-flex align-items-center justify-content-center flex-shrink-0"
                        style={{ width: '38px', height: '38px' }}
                        disabled={!canSend}
                        aria-label="Send message"
                        title="Send question (Enter)"
                    >
                        {disabled ? (
                            <span className="spinner-border spinner-border-sm" role="status"></span>
                        ) : (
                            <i className="bi bi-send-fill" style={{ fontSize: '0.9rem' }}></i>
                        )}
                    </button>
                </div>

                <div className="d-flex align-items-center justify-content-between px-1" style={{ fontSize: '0.75rem' }}>
                    <span className="text-muted">
                        <kbd className="bg-light text-secondary border px-1 py-0 me-1">Enter</kbd> to send, <kbd className="bg-light text-secondary border px-1 py-0 me-1">Shift + Enter</kbd> for new line
                    </span>
                    <span className={isOverLimit ? 'text-danger fw-bold' : 'text-muted'}>
                        {charCount} / {maxLength}
                    </span>
                </div>
            </form>
        </div>
    );
};

export default ChatInput;
