import React from 'react';

/**
 * Sidebar displaying conversation history, New Chat action, status filtering, and session management.
 * Fully responsive: desktop pinned sidebar and mobile slide-out drawer.
 */
const ChatSidebar = ({
    conversations = [],
    activeId = null,
    onSelectConversation,
    onNewChat,
    onArchiveConversation,
    onDeleteConversation,
    loadingList = false,
    creatingNew = false,
    isOpenMobile = false,
    onCloseMobile,
    filterStatus = 'ACTIVE',
    setFilterStatus
}) => {
    const formatTimestamp = (isoDate) => {
        if (!isoDate) return '';
        try {
            const date = new Date(isoDate);
            const now = new Date();
            const diffDays = Math.floor((now - date) / (1000 * 60 * 60 * 24));

            if (diffDays === 0) {
                return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            }
            if (diffDays === 1) return 'Yesterday';
            if (diffDays < 7) return `${diffDays}d ago`;
            return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
        } catch {
            return '';
        }
    };

    const sidebarContent = (
        <div className="d-flex flex-column h-100 bg-white border-end" style={{ width: '300px' }}>
            {/* Header & Branding */}
            <div className="p-3 border-bottom d-flex align-items-center justify-content-between">
                <div className="d-flex align-items-center gap-2">
                    <div
                        className="rounded-circle d-flex align-items-center justify-content-center text-white"
                        style={{
                            width: '32px',
                            height: '32px',
                            background: 'linear-gradient(135deg, #0f172a 0%, #2563eb 100%)'
                        }}
                    >
                        <i className="bi bi-robot" style={{ fontSize: '0.95rem' }}></i>
                    </div>
                    <div>
                        <div className="fw-bold text-dark small">GateVault AI</div>
                        <div className="text-muted" style={{ fontSize: '0.65rem' }}>KNOWLEDGE ASSISTANT</div>
                    </div>
                </div>

                {/* Mobile close button */}
                <button
                    type="button"
                    className="btn btn-link text-secondary d-md-none p-0"
                    onClick={onCloseMobile}
                    aria-label="Close menu"
                >
                    <i className="bi bi-x-lg"></i>
                </button>
            </div>

            {/* New Chat Button */}
            <div className="p-3 pb-2">
                <button
                    type="button"
                    className="btn btn-primary w-100 d-flex align-items-center justify-content-center gap-2 rounded-3 shadow-sm py-2"
                    onClick={onNewChat}
                    disabled={creatingNew}
                >
                    {creatingNew ? (
                        <span className="spinner-border spinner-border-sm" role="status"></span>
                    ) : (
                        <i className="bi bi-plus-lg fs-6"></i>
                    )}
                    <span className="fw-semibold small">New Conversation</span>
                </button>
            </div>

            {/* Filter Pills */}
            <div className="px-3 pb-2">
                <div className="d-flex bg-light p-1 rounded-2 border" style={{ fontSize: '0.75rem' }}>
                    <button
                        type="button"
                        className={`btn btn-sm flex-grow-1 border-0 rounded-2 py-1 ${filterStatus === 'ACTIVE' ? 'bg-white fw-bold shadow-sm text-primary' : 'text-secondary'}`}
                        onClick={() => setFilterStatus('ACTIVE')}
                    >
                        Active
                    </button>
                    <button
                        type="button"
                        className={`btn btn-sm flex-grow-1 border-0 rounded-2 py-1 ${filterStatus === 'ARCHIVED' ? 'bg-white fw-bold shadow-sm text-primary' : 'text-secondary'}`}
                        onClick={() => setFilterStatus('ARCHIVED')}
                    >
                        Archived
                    </button>
                    <button
                        type="button"
                        className={`btn btn-sm flex-grow-1 border-0 rounded-2 py-1 ${filterStatus === null ? 'bg-white fw-bold shadow-sm text-primary' : 'text-secondary'}`}
                        onClick={() => setFilterStatus(null)}
                    >
                        All
                    </button>
                </div>
            </div>

            {/* Conversation List */}
            <div className="flex-grow-1 overflow-auto px-2 py-1">
                {loadingList ? (
                    <div className="d-flex flex-column gap-2 p-2">
                        {[1, 2, 3, 4].map((n) => (
                            <div key={n} className="p-2 rounded-2 bg-light placeholder-glow border">
                                <span className="placeholder col-8 d-block mb-1"></span>
                                <span className="placeholder col-4 d-block" style={{ height: '10px' }}></span>
                            </div>
                        ))}
                    </div>
                ) : conversations.length === 0 ? (
                    <div className="text-center py-5 px-3 text-secondary">
                        <i className="bi bi-chat-left-dots text-muted fs-3 d-block mb-2"></i>
                        <div className="small fw-medium">No conversations found</div>
                        <div className="text-muted" style={{ fontSize: '0.75rem' }}>
                            {filterStatus === 'ARCHIVED' ? 'No archived chats.' : 'Start a new chat to ask questions.'}
                        </div>
                    </div>
                ) : (
                    <div className="d-flex flex-column gap-1">
                        {conversations.map((conv) => {
                            const isActive = conv.id === activeId;
                            const isArchived = conv.status === 'ARCHIVED';

                            return (
                                <div
                                    key={conv.id}
                                    onClick={() => onSelectConversation(conv.id)}
                                    className={`group d-flex align-items-center justify-content-between p-2 rounded-2 cursor-pointer transition-all border ${
                                        isActive
                                            ? 'bg-primary bg-opacity-10 border-primary border-opacity-25 text-primary'
                                            : 'bg-white border-transparent hover-bg-light text-dark'
                                    }`}
                                    style={{ cursor: 'pointer' }}
                                >
                                    <div className="d-flex align-items-center gap-2 overflow-hidden me-2" style={{ minWidth: 0 }}>
                                        <i
                                            className={`bi ${isArchived ? 'bi-archive' : 'bi-chat-left-text'} ${
                                                isActive ? 'text-primary' : 'text-muted'
                                            }`}
                                            style={{ fontSize: '0.9rem' }}
                                        ></i>
                                        <div className="overflow-hidden">
                                            <div
                                                className={`text-truncate small ${isActive ? 'fw-bold text-primary' : 'fw-medium text-dark'}`}
                                                title={conv.title}
                                            >
                                                {conv.title || 'Untitled'}
                                            </div>
                                            <div className="d-flex align-items-center gap-1 text-muted" style={{ fontSize: '0.7rem' }}>
                                                <span>{formatTimestamp(conv.last_message_at || conv.updated_at)}</span>
                                                {conv.messages_count > 0 && (
                                                    <span>• {conv.messages_count} msgs</span>
                                                )}
                                            </div>
                                        </div>
                                    </div>

                                    {/* Action dropdown */}
                                    <div className="dropdown flex-shrink-0" onClick={(e) => e.stopPropagation()}>
                                        <button
                                            type="button"
                                            className="btn btn-link btn-sm text-secondary p-0 px-1 border-0"
                                            data-bs-toggle="dropdown"
                                            aria-expanded="false"
                                            title="Options"
                                        >
                                            <i className="bi bi-three-dots-vertical" style={{ fontSize: '0.8rem' }}></i>
                                        </button>
                                        <ul className="dropdown-menu dropdown-menu-end shadow-sm border-0 rounded-3 small">
                                            {!isArchived && (
                                                <li>
                                                    <button
                                                        type="button"
                                                        className="dropdown-item d-flex align-items-center gap-2 py-1"
                                                        onClick={() => onArchiveConversation(conv)}
                                                    >
                                                        <i className="bi bi-archive text-secondary"></i>
                                                        <span>Archive</span>
                                                    </button>
                                                </li>
                                            )}
                                            <li>
                                                <button
                                                    type="button"
                                                    className="dropdown-item d-flex align-items-center gap-2 py-1 text-danger"
                                                    onClick={() => onDeleteConversation(conv)}
                                                >
                                                    <i className="bi bi-trash3"></i>
                                                    <span>Delete</span>
                                                </button>
                                            </li>
                                        </ul>
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                )}
            </div>
        </div>
    );

    return (
        <>
            {/* Desktop Pinned Sidebar */}
            <div className="d-none d-md-block h-100 flex-shrink-0">
                {sidebarContent}
            </div>

            {/* Mobile Slide-Out Drawer */}
            {isOpenMobile && (
                <div
                    className="position-fixed top-0 start-0 w-100 h-100 d-md-none"
                    style={{ zIndex: 1055, backgroundColor: 'rgba(15, 23, 42, 0.65)' }}
                    onClick={onCloseMobile}
                >
                    <div
                        className="h-100 shadow-lg"
                        style={{ width: '300px' }}
                        onClick={(e) => e.stopPropagation()}
                    >
                        {sidebarContent}
                    </div>
                </div>
            )}
        </>
    );
};

export default ChatSidebar;
