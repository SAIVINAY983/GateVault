import React from 'react';

/**
 * Header of the active chat area displaying title, status, mobile sidebar toggle, and action buttons.
 */
const ChatHeader = ({
    conversation,
    onToggleSidebar,
    onNewChat,
    onArchive,
    onDelete,
    creatingNew = false
}) => {
    const isArchived = conversation?.status === 'ARCHIVED';

    return (
        <div className="border-bottom bg-white py-2 px-3 px-md-4 d-flex align-items-center justify-content-between flex-shrink-0" style={{ minHeight: '60px' }}>
            <div className="d-flex align-items-center gap-2 overflow-hidden me-2">
                {/* Mobile sidebar toggle button */}
                <button
                    type="button"
                    className="btn btn-light d-md-none p-1 px-2 me-1 text-secondary"
                    onClick={onToggleSidebar}
                    aria-label="Toggle conversation history"
                    title="Toggle conversations"
                >
                    <i className="bi bi-layout-sidebar-inset fs-5"></i>
                </button>

                <div className="d-flex align-items-center gap-2 overflow-hidden">
                    <div
                        className="rounded-circle d-flex align-items-center justify-content-center text-primary bg-primary bg-opacity-10 flex-shrink-0"
                        style={{ width: '32px', height: '32px' }}
                    >
                        <i className="bi bi-chat-dots-fill" style={{ fontSize: '0.9rem' }}></i>
                    </div>
                    <div className="overflow-hidden">
                        <div className="d-flex align-items-center gap-2">
                            <h6 className="mb-0 fw-bold text-dark text-truncate" title={conversation?.title || 'GateVault AI Session'}>
                                {conversation?.title || 'New Conversation'}
                            </h6>
                            {isArchived ? (
                                <span className="badge bg-secondary bg-opacity-10 text-secondary border border-secondary border-opacity-25" style={{ fontSize: '0.7rem' }}>
                                    <i className="bi bi-archive me-1"></i>Archived
                                </span>
                            ) : (
                                <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25" style={{ fontSize: '0.7rem' }}>
                                    <i className="bi bi-circle-fill me-1" style={{ fontSize: '0.45rem' }}></i>Active
                                </span>
                            )}
                        </div>
                    </div>
                </div>
            </div>

            {/* Quick Actions */}
            <div className="d-flex align-items-center gap-1 flex-shrink-0">
                <button
                    type="button"
                    className="btn btn-outline-primary btn-sm d-flex align-items-center gap-1 rounded-2"
                    onClick={onNewChat}
                    disabled={creatingNew}
                    title="Start new conversation"
                >
                    {creatingNew ? (
                        <span className="spinner-border spinner-border-sm" role="status"></span>
                    ) : (
                        <i className="bi bi-plus-lg"></i>
                    )}
                    <span className="d-none d-sm-inline">New Chat</span>
                </button>

                {conversation && (
                    <div className="dropdown">
                        <button
                            className="btn btn-light btn-sm text-secondary rounded-2 px-2"
                            type="button"
                            data-bs-toggle="dropdown"
                            aria-expanded="false"
                            title="Conversation actions"
                        >
                            <i className="bi bi-three-dots-vertical"></i>
                        </button>
                        <ul className="dropdown-menu dropdown-menu-end shadow-sm border-0 rounded-3 small">
                            {!isArchived && (
                                <li>
                                    <button
                                        type="button"
                                        className="dropdown-item d-flex align-items-center gap-2 py-2"
                                        onClick={onArchive}
                                    >
                                        <i className="bi bi-archive text-secondary"></i>
                                        <span>Archive Chat</span>
                                    </button>
                                </li>
                            )}
                            <li>
                                <button
                                    type="button"
                                    className="dropdown-item d-flex align-items-center gap-2 py-2 text-danger"
                                    onClick={onDelete}
                                >
                                    <i className="bi bi-trash3"></i>
                                    <span>Delete Chat</span>
                                </button>
                            </li>
                        </ul>
                    </div>
                )}
            </div>
        </div>
    );
};

export default ChatHeader;
