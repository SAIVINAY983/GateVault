import React from 'react';

/**
 * Empty conversation welcome screen with role-tailored prompt suggestions.
 */
const EmptyChatState = ({ userRole = 'RESIDENT', onSelectPrompt }) => {
    const rolePrompts = {
        RESIDENT: [
            { text: 'How do I collect my parcel using the OTP code?', icon: 'bi-qr-code-scan' },
            { text: 'Can a flatmate or guest collect a parcel on my behalf?', icon: 'bi-people' },
            { text: 'What is the procedure if my delivery is damaged?', icon: 'bi-shield-exclamation' },
            { text: 'What are the parcel pickup hours at the clubhouse?', icon: 'bi-clock' },
        ],
        GUARD: [
            { text: 'What is the gatehouse courier verification protocol?', icon: 'bi-person-badge' },
            { text: 'How do I handle oversized or unassigned parcel deliveries?', icon: 'bi-box-seam' },
            { text: 'What are the emergency siren and incident procedures?', icon: 'bi-exclamation-triangle' },
            { text: 'What is the policy for courier bypass gate passes?', icon: 'bi-key' },
        ],
        ADMIN: [
            { text: 'What are the community delivery and storage guidelines?', icon: 'bi-file-earmark-ruled' },
            { text: 'How does smart shelf assignment and overflow work?', icon: 'bi-bookshelf' },
            { text: 'What are the procedures for parcel audit logs and backups?', icon: 'bi-shield-lock' },
            { text: 'What are the security guard shift handover requirements?', icon: 'bi-arrow-left-right' },
        ],
    };

    const prompts = rolePrompts[userRole] || rolePrompts.RESIDENT;

    return (
        <div className="d-flex flex-column align-items-center justify-content-center text-center my-auto py-5 px-3">
            <div
                className="rounded-circle d-flex align-items-center justify-content-center text-white mb-3"
                style={{
                    width: '64px',
                    height: '64px',
                    background: 'linear-gradient(135deg, #0f172a 0%, #2563eb 100%)',
                    boxShadow: '0 8px 16px rgba(37,99,235,0.25)'
                }}
            >
                <i className="bi bi-robot fs-2"></i>
            </div>

            <h4 className="fw-bold text-dark mb-1">GateVault AI Assistant</h4>
            <p className="text-secondary small mb-4" style={{ maxWidth: '520px' }}>
                Your intelligent guide for community policies, gatehouse procedures, parcel pickup rules,
                and safety protocols. All answers are strictly verified against GateVault documentation.
            </p>

            <div className="w-100" style={{ maxWidth: '640px' }}>
                <div className="small fw-semibold text-muted text-uppercase mb-2 text-start px-1" style={{ letterSpacing: '0.04em', fontSize: '0.75rem' }}>
                    Suggested Questions
                </div>
                <div className="row g-2">
                    {prompts.map((item, index) => (
                        <div key={index} className="col-12 col-sm-6">
                            <button
                                type="button"
                                className="btn btn-outline-secondary w-100 text-start p-2 p-md-3 rounded-3 bg-white border border-light-subtle shadow-sm h-100 d-flex align-items-center gap-2 hover-shadow transition-all"
                                onClick={() => onSelectPrompt && onSelectPrompt(item.text)}
                                style={{ textAlign: 'left', fontSize: '0.85rem' }}
                            >
                                <i className={`bi ${item.icon} text-primary fs-5 flex-shrink-0`}></i>
                                <span className="text-dark fw-medium line-clamp-2">{item.text}</span>
                            </button>
                        </div>
                    ))}
                </div>
            </div>
        </div>
    );
};

export default EmptyChatState;
