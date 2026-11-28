import React, { useState } from 'react';

/**
 * Renders verified document citations for grounded AI responses.
 * Strictly adheres to GateVault privacy: no raw file URLs or backend paths.
 */
const SourceCitations = ({ sources = [] }) => {
    const [isExpanded, setIsExpanded] = useState(false);

    if (!sources || sources.length === 0) {
        return null;
    }

    const visibleSources = isExpanded ? sources : sources.slice(0, 3);
    const hasMore = sources.length > 3;

    return (
        <div className="mt-3 pt-3 border-top border-light-subtle">
            <div className="d-flex align-items-center justify-content-between mb-2">
                <div className="d-flex align-items-center gap-2">
                    <i className="bi bi-journal-bookmark-fill text-primary" style={{ fontSize: '0.85rem' }}></i>
                    <span className="small fw-semibold text-secondary text-uppercase" style={{ letterSpacing: '0.04em', fontSize: '0.75rem' }}>
                        Sources & Verification ({sources.length})
                    </span>
                </div>
                {hasMore && (
                    <button
                        type="button"
                        className="btn btn-link btn-sm p-0 text-decoration-none text-primary"
                        style={{ fontSize: '0.75rem' }}
                        onClick={() => setIsExpanded(!isExpanded)}
                    >
                        {isExpanded ? 'Show less' : `+${sources.length - 3} more`}
                    </button>
                )}
            </div>

            <div className="d-flex flex-column gap-1">
                {visibleSources.map((src, idx) => {
                    const marker = src.source_id || `[S${idx + 1}]`;
                    const title = src.document_title || 'Knowledge Base Document';
                    const pageText = src.page_number ? `Page ${src.page_number}` : 'Reference';

                    return (
                        <div
                            key={src.chunk_id || idx}
                            className="d-flex align-items-center justify-content-between p-2 rounded-2 bg-light border border-light-subtle small"
                            style={{ fontSize: '0.8rem' }}
                        >
                            <div className="d-flex align-items-center gap-2 text-truncate me-2">
                                <span className="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 px-1 py-0 fw-bold">
                                    {marker}
                                </span>
                                <span className="fw-medium text-dark text-truncate" title={title}>
                                    {title}
                                </span>
                            </div>
                            <span className="text-muted text-nowrap" style={{ fontSize: '0.75rem' }}>
                                <i className="bi bi-file-earmark-text me-1"></i>
                                {pageText}
                            </span>
                        </div>
                    );
                })}
            </div>
        </div>
    );
};

export default SourceCitations;
