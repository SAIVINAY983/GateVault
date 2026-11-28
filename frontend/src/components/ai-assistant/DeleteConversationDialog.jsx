import React from 'react';

/**
 * Confirmation dialog before permanently deleting a chat conversation.
 */
const DeleteConversationDialog = ({ isOpen, conversationTitle, onConfirm, onCancel, deleting = false }) => {
    if (!isOpen) return null;

    return (
        <div
            className="modal show d-block"
            tabIndex="-1"
            style={{ backgroundColor: 'rgba(15, 23, 42, 0.65)', zIndex: 1060 }}
        >
            <div className="modal-dialog modal-dialog-centered" style={{ maxWidth: '440px' }}>
                <div className="modal-content border-0 shadow-lg rounded-3">
                    <div className="modal-header border-0 pb-0">
                        <div className="d-flex align-items-center gap-2 text-danger">
                            <i className="bi bi-trash3-fill fs-5"></i>
                            <h5 className="modal-title fw-bold">Delete Conversation?</h5>
                        </div>
                        <button
                            type="button"
                            className="btn-close"
                            onClick={onCancel}
                            disabled={deleting}
                            aria-label="Close"
                        ></button>
                    </div>
                    <div className="modal-body py-3">
                        <p className="text-secondary mb-2" style={{ fontSize: '0.9rem' }}>
                            Are you sure you want to delete <strong className="text-dark">"{conversationTitle || 'this conversation'}"</strong>?
                        </p>
                        <p className="small text-danger mb-0">
                            <i className="bi bi-exclamation-triangle-fill me-1"></i>
                            All messages and verification records in this session will be permanently erased. This cannot be undone.
                        </p>
                    </div>
                    <div className="modal-footer border-0 pt-0">
                        <button
                            type="button"
                            className="btn btn-light btn-sm px-3"
                            onClick={onCancel}
                            disabled={deleting}
                        >
                            Cancel
                        </button>
                        <button
                            type="button"
                            className="btn btn-danger btn-sm px-3 d-flex align-items-center gap-2"
                            onClick={onConfirm}
                            disabled={deleting}
                        >
                            {deleting && <span className="spinner-border spinner-border-sm" role="status"></span>}
                            <span>{deleting ? 'Deleting...' : 'Delete Permanently'}</span>
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default DeleteConversationDialog;
