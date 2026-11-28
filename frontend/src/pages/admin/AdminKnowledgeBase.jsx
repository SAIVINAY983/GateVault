import React, { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import axiosInstance from '../../api/axiosInstance';

const CATEGORY_COLORS = {
    COMMUNITY_DELIVERY_POLICIES: 'bg-primary',
    PARCEL_HANDLING_PROCEDURES: 'bg-info text-dark',
    PARCEL_PICKUP_INSTRUCTIONS: 'bg-success',
    SECURITY_GUARD_GUIDELINES: 'bg-warning text-dark',
    RESIDENT_USER_MANUAL: 'bg-secondary',
    ADMINISTRATOR_GUIDELINES: 'bg-danger',
    FREQUENTLY_ASKED_QUESTIONS: 'bg-dark',
    EMERGENCY_PRIORITY_PROCEDURES: 'bg-danger bg-opacity-75',
};

const FORMAT_ICONS = {
    PDF: { icon: 'bi-filetype-pdf', color: 'text-danger' },
    DOCX: { icon: 'bi-filetype-docx', color: 'text-primary' },
    TXT: { icon: 'bi-filetype-txt', color: 'text-secondary' },
};

const AdminKnowledgeBase = () => {
    const [documents, setDocuments] = useState([]);
    const [categories, setCategories] = useState([]);
    const [statusData, setStatusData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [successMsg, setSuccessMsg] = useState('');

    // Filters
    const [searchQuery, setSearchQuery] = useState('');
    const [selectedCategory, setSelectedCategory] = useState('');
    const [selectedStatus, setSelectedStatus] = useState('');
    const [selectedFormat, setSelectedFormat] = useState('');

    // Upload Modal State
    const [showUploadModal, setShowUploadModal] = useState(false);
    const [uploadTitle, setUploadTitle] = useState('');
    const [uploadDescription, setUploadDescription] = useState('');
    const [uploadCategory, setUploadCategory] = useState('COMMUNITY_DELIVERY_POLICIES');
    const [uploadRoles, setUploadRoles] = useState(['ADMIN', 'GUARD', 'RESIDENT']);
    const [uploadFile, setUploadFile] = useState(null);
    const [uploading, setUploading] = useState(false);
    const [uploadError, setUploadError] = useState('');

    // Edit Modal State
    const [editingDoc, setEditingDoc] = useState(null);
    const [editTitle, setEditTitle] = useState('');
    const [editDescription, setEditDescription] = useState('');
    const [editCategory, setEditCategory] = useState('');
    const [editRoles, setEditRoles] = useState([]);
    const [editStatus, setEditStatus] = useState('ACTIVE');
    const [editFile, setEditFile] = useState(null);
    const [updating, setUpdating] = useState(false);
    const [editError, setEditError] = useState('');

    // Delete / Deactivate Modal State
    const [deletingDoc, setDeletingDoc] = useState(null);
    const [isPermanentDelete, setIsPermanentDelete] = useState(false);
    const [deleting, setDeleting] = useState(false);

    // Phase 2: Processing and Chunks Preview Modal State
    const [processingDocId, setProcessingDocId] = useState(null);
    const [previewDoc, setPreviewDoc] = useState(null);
    const [activeTab, setActiveTab] = useState('preview'); // 'preview' | 'chunks'
    const [previewData, setPreviewData] = useState(null);
    const [chunksData, setChunksData] = useState(null);
    const [chunksPage, setChunksPage] = useState(1);
    const [loadingPreview, setLoadingPreview] = useState(false);

    // Phase 3: ChromaDB Vector Embeddings & Semantic Search State
    const [vectorStats, setVectorStats] = useState(null);
    const [embeddingDocId, setEmbeddingDocId] = useState(null);
    const [generatingEmbeddings, setGeneratingEmbeddings] = useState(false);

    // Semantic Search Modal State
    const [showSearchModal, setShowSearchModal] = useState(false);
    const [searchPrompt, setSearchPrompt] = useState('');
    const [searchCategoryFilter, setSearchCategoryFilter] = useState('');
    const [searchTopK, setSearchTopK] = useState(5);
    const [searchMinSim, setSearchMinSim] = useState(0.0);
    const [searchResults, setSearchResults] = useState(null);
    const [searching, setSearching] = useState(false);
    const [searchError, setSearchError] = useState('');

    // Vector DB Reconciliation Modal State
    const [showReconcileModal, setShowReconcileModal] = useState(false);
    const [reconcileReport, setReconcileReport] = useState(null);
    const [loadingReconcile, setLoadingReconcile] = useState(false);
    const [syncingReconcile, setSyncingReconcile] = useState(false);

    // Fetch documents, categories, system status, and ChromaDB vector stats
    const fetchData = async () => {
        try {
            setLoading(true);
            setError('');

            const [docsRes, catsRes, statusRes, vectorRes] = await Promise.all([
                axiosInstance.get('rag/documents/'),
                axiosInstance.get('rag/categories/'),
                axiosInstance.get('rag/knowledge-base/status/'),
                axiosInstance.get('rag/embeddings/status/').catch(() => ({ data: null }))
            ]);

            setDocuments(docsRes.data.results || []);
            setCategories(catsRes.data.categories || []);
            setStatusData(statusRes.data);
            setVectorStats(vectorRes?.data || null);
        } catch (err) {
            console.error('Failed to load knowledge base data', err);
            setError(err.response?.data?.error || 'Failed to connect to RAG Knowledge Base.');
        } finally {
            setLoading(false);
        }
    };

    // Phase 3: Embed a single document
    const handleEmbedDocument = async (doc, forceReembed = false) => {
        try {
            setEmbeddingDocId(doc.id);
            setError('');
            setSuccessMsg('');
            const res = await axiosInstance.post(`rag/documents/${doc.id}/embed/`, {
                force_reembed: forceReembed
            });
            const result = res.data;
            if (result.embedding_status === 'COMPLETED' || result.result?.success) {
                setSuccessMsg(`Generated vector embeddings for "${doc.title}" successfully (${result.embedded_chunks || 0} vectors stored in ChromaDB)!`);
            } else {
                setError(`Embedding incomplete: ${result.embedding_error || 'Check status.'}`);
            }
            fetchData();
        } catch (err) {
            const data = err.response?.data;
            setError(data?.error || data?.result?.error || 'Failed to generate vector embeddings.');
        } finally {
            setEmbeddingDocId(null);
        }
    };

    // Phase 3: Embed all pending documents
    const handleGenerateAllEmbeddings = async () => {
        try {
            setGeneratingEmbeddings(true);
            setError('');
            setSuccessMsg('');
            const res = await axiosInstance.post('rag/embeddings/generate/', {});
            const stats = res.data.result || {};
            setSuccessMsg(`Batch embedding completed! Succeeded: ${stats.succeeded_docs || 0}, Failed: ${stats.failed_docs || 0} of ${stats.total_eligible || 0} eligible docs.`);
            fetchData();
        } catch (err) {
            setError(err.response?.data?.error || 'Failed to generate embeddings for pending documents.');
        } finally {
            setGeneratingEmbeddings(false);
        }
    };

    // Phase 3: Open vector reconciliation modal
    const handleOpenReconciliation = async () => {
        setShowReconcileModal(true);
        setLoadingReconcile(true);
        try {
            const res = await axiosInstance.get('rag/embeddings/reconciliation/');
            setReconcileReport(res.data);
        } catch (err) {
            setError('Failed to fetch vector database reconciliation report.');
        } finally {
            setLoadingReconcile(false);
        }
    };

    // Phase 3: Sync & repair reconciliation discrepancies
    const handleSyncReconciliation = async () => {
        setSyncingReconcile(true);
        try {
            const res = await axiosInstance.post('rag/embeddings/reconciliation/', {
                purge_orphans: true,
                reembed_missing: true
            });
            setSuccessMsg('Vector database reconciliation and repair completed!');
            setReconcileReport(res.data.post_sync_status);
            fetchData();
        } catch (err) {
            setError('Vector database sync repair failed.');
        } finally {
            setSyncingReconcile(false);
        }
    };

    // Phase 3: Semantic Search query execution
    const handleExecuteSearch = async (e) => {
        if (e) e.preventDefault();
        if (!searchPrompt.trim()) return;
        setSearching(true);
        setSearchError('');
        try {
            const payload = {
                query: searchPrompt.trim(),
                top_k: Number(searchTopK) || 5,
                min_similarity: Number(searchMinSim) || 0.0
            };
            if (searchCategoryFilter) {
                payload.category = searchCategoryFilter;
            }
            const res = await axiosInstance.post('rag/search/', payload);
            setSearchResults(res.data);
        } catch (err) {
            const data = err.response?.data;
            setSearchError(data?.error || data?.query?.[0] || 'Semantic similarity search failed.');
        } finally {
            setSearching(false);
        }
    };

    useEffect(() => {
        fetchData();
    }, []);

    // Synchronize default permitted roles when selecting category in upload modal
    const handleCategoryChange = (catId) => {
        setUploadCategory(catId);
        const found = categories.find(c => c.id === catId);
        if (found && found.default_roles) {
            setUploadRoles(found.default_roles);
        }
    };

    const toggleRole = (rolesList, setRolesList, role) => {
        if (role === 'ADMIN') return;
        if (rolesList.includes(role)) {
            setRolesList(rolesList.filter(r => r !== role));
        } else {
            setRolesList([...rolesList, role]);
        }
    };

    // Handle Upload
    const handleUploadSubmit = async (e) => {
        e.preventDefault();
        if (!uploadTitle.trim()) {
            return setUploadError('Please provide a document title.');
        }
        if (!uploadFile) {
            return setUploadError('Please select a document file (.pdf, .docx, .txt).');
        }

        setUploading(true);
        setUploadError('');

        const formData = new FormData();
        formData.append('title', uploadTitle.trim());
        formData.append('description', uploadDescription.trim());
        formData.append('category', uploadCategory);
        uploadRoles.forEach(r => formData.append('allowed_roles', r));
        formData.append('file', uploadFile);

        try {
            await axiosInstance.post('rag/documents/upload/', formData, {
                headers: { 'Content-Type': 'multipart/form-data' }
            });

            setSuccessMsg(`Document "${uploadTitle}" uploaded and processed into chunks.`);
            setShowUploadModal(false);
            setUploadTitle('');
            setUploadDescription('');
            setUploadFile(null);
            fetchData();
        } catch (err) {
            const data = err.response?.data;
            let msg = 'Failed to upload document.';
            if (data?.details?.file) {
                msg = Array.isArray(data.details.file) ? data.details.file.join(' ') : data.details.file;
            } else if (data?.details?.title) {
                msg = Array.isArray(data.details.title) ? data.details.title.join(' ') : data.details.title;
            } else if (data?.error) {
                msg = data.error;
            }
            setUploadError(msg);
        } finally {
            setUploading(false);
        }
    };

    // Phase 2: Process / Re-process Document Action
    const handleProcessDocument = async (doc) => {
        try {
            setProcessingDocId(doc.id);
            setError('');

            const res = await axiosInstance.post(`rag/documents/${doc.id}/process/`, {
                target_chunk_tokens: 800,
                overlap_tokens: 120
            });

            const result = res.data;
            if (result.status === 'COMPLETED') {
                setSuccessMsg(`Document "${doc.title}" processed successfully into ${result.total_chunks} chunks (${result.extracted_chars} characters).`);
            } else if (result.status === 'OCR_REQUIRED') {
                setError(`Document "${doc.title}": ${result.error || 'Scanned image-only PDF detected. Requires OCR.'}`);
            } else {
                setError(`Processing failed: ${result.error || 'Extraction error.'}`);
            }

            fetchData();
            // If preview modal is open for this doc, refresh preview
            if (previewDoc && previewDoc.id === doc.id) {
                loadPreviewDetails(doc, chunksPage);
            }
        } catch (err) {
            const data = err.response?.data;
            setError(data?.error || data?.result?.error || 'Failed to process document text extraction.');
            fetchData();
        } finally {
            setProcessingDocId(null);
        }
    };

    // Phase 2: Load Preview & Chunks Modal Data
    const loadPreviewDetails = async (doc, page = 1) => {
        try {
            setLoadingPreview(true);
            const [prevRes, chunksRes] = await Promise.all([
                axiosInstance.get(`rag/documents/${doc.id}/preview/`),
                axiosInstance.get(`rag/documents/${doc.id}/chunks/?page=${page}&page_size=15`)
            ]);
            setPreviewData(prevRes.data);
            setChunksData(chunksRes.data);
            setChunksPage(page);
        } catch (err) {
            console.error('Failed to load document preview or chunks', err);
        } finally {
            setLoadingPreview(false);
        }
    };

    const handleOpenPreview = (doc) => {
        setPreviewDoc(doc);
        setActiveTab('preview');
        loadPreviewDetails(doc, 1);
    };

    const handleChunksPageChange = (newPage) => {
        if (!previewDoc || newPage < 1 || (chunksData && newPage > chunksData.total_pages)) return;
        loadPreviewDetails(previewDoc, newPage);
    };

    // Open Edit Modal
    const handleOpenEdit = (doc) => {
        setEditingDoc(doc);
        setEditTitle(doc.title);
        setEditDescription(doc.description || '');
        setEditCategory(doc.category);
        setEditRoles(doc.allowed_roles || ['ADMIN']);
        setEditStatus(doc.status);
        setEditFile(null);
        setEditError('');
    };

    // Handle Update Submit
    const handleEditSubmit = async (e) => {
        e.preventDefault();
        if (!editTitle.trim()) {
            return setEditError('Document title cannot be empty.');
        }

        setUpdating(true);
        setEditError('');

        try {
            if (editFile) {
                const formData = new FormData();
                formData.append('title', editTitle.trim());
                formData.append('description', editDescription.trim());
                formData.append('category', editCategory);
                formData.append('status', editStatus);
                editRoles.forEach(r => formData.append('allowed_roles', r));
                formData.append('file', editFile);
                formData.append('change_summary', 'Admin updated document file and metadata');

                await axiosInstance.put(`rag/documents/${editingDoc.id}/`, formData, {
                    headers: { 'Content-Type': 'multipart/form-data' }
                });
            } else {
                await axiosInstance.put(`rag/documents/${editingDoc.id}/`, {
                    title: editTitle.trim(),
                    description: editDescription.trim(),
                    category: editCategory,
                    status: editStatus,
                    allowed_roles: editRoles,
                });
            }

            setSuccessMsg(`Document "${editTitle}" updated successfully.`);
            setEditingDoc(null);
            fetchData();
        } catch (err) {
            setEditError(err.response?.data?.error || 'Failed to update document.');
        } finally {
            setUpdating(false);
        }
    };

    // Handle Delete or Deactivate
    const handleDeleteSubmit = async (e) => {
        e.preventDefault();
        if (!deletingDoc) return;

        setDeleting(true);
        try {
            const url = isPermanentDelete 
                ? `rag/documents/${deletingDoc.id}/?permanent=true`
                : `rag/documents/${deletingDoc.id}/`;

            await axiosInstance.delete(url);

            setSuccessMsg(
                isPermanentDelete 
                    ? `Document "${deletingDoc.title}" permanently deleted.`
                    : `Document "${deletingDoc.title}" deactivated.`
            );
            setDeletingDoc(null);
            setIsPermanentDelete(false);
            fetchData();
        } catch (err) {
            setError(err.response?.data?.error || 'Failed to delete/deactivate document.');
        } finally {
            setDeleting(false);
        }
    };

    // Handle Secure Download
    const handleDownload = async (doc) => {
        try {
            const response = await axiosInstance.get(`rag/documents/${doc.id}/download/`, {
                responseType: 'blob'
            });
            const blob = new Blob([response.data]);
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = doc.original_filename || `${doc.title}.${doc.file_type.toLowerCase()}`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(url);
        } catch (err) {
            alert('Failed to download document. Please check server permissions.');
        }
    };

    // Filtered documents list
    const filteredDocs = useMemo(() => {
        return documents.filter(doc => {
            const matchesSearch = !searchQuery || 
                doc.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
                (doc.description || '').toLowerCase().includes(searchQuery.toLowerCase()) ||
                (doc.original_filename || '').toLowerCase().includes(searchQuery.toLowerCase());

            const matchesCategory = !selectedCategory || doc.category === selectedCategory;
            const matchesStatus = !selectedStatus || doc.status === selectedStatus;
            const matchesFormat = !selectedFormat || doc.file_type === selectedFormat;

            return matchesSearch && matchesCategory && matchesStatus && matchesFormat;
        });
    }, [documents, searchQuery, selectedCategory, selectedStatus, selectedFormat]);

    const formatBytes = (bytes) => {
        if (!bytes || bytes === 0) return '0 B';
        if (bytes < 1024) return `${bytes} B`;
        if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
        return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    };

    const renderProcessingBadge = (doc) => {
        const isProcessing = processingDocId === doc.id;
        if (isProcessing) {
            return (
                <span className="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 py-1 px-2">
                    <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                    Processing...
                </span>
            );
        }

        switch (doc.processing_status) {
            case 'COMPLETED':
                return (
                    <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25 py-1 px-2" title={`${doc.total_chunks} chunks ready`}>
                        <i className="bi bi-check-circle-fill me-1"></i>
                        {doc.total_chunks} chunks
                    </span>
                );
            case 'PROCESSING':
                return (
                    <span className="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 py-1 px-2">
                        <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                        Processing
                    </span>
                );
            case 'OCR_REQUIRED':
                return (
                    <span className="badge bg-warning bg-opacity-10 text-dark border border-warning border-opacity-25 py-1 px-2" title={doc.processing_error || 'Scanned PDF requires OCR'}>
                        <i className="bi bi-image me-1 text-warning"></i>
                        OCR Required
                    </span>
                );
            case 'FAILED':
                return (
                    <span className="badge bg-danger bg-opacity-10 text-danger border border-danger border-opacity-25 py-1 px-2" title={doc.processing_error || 'Extraction failed'}>
                        <i className="bi bi-exclamation-triangle-fill me-1"></i>
                        Failed
                    </span>
                );
            default:
                return (
                    <span className="badge bg-secondary bg-opacity-10 text-secondary border py-1 px-2">
                        <i className="bi bi-clock me-1"></i>
                        Uploaded
                    </span>
                );
        }
    };

    const renderEmbeddingBadge = (doc) => {
        const isEmbedding = embeddingDocId === doc.id;
        if (isEmbedding) {
            return (
                <span className="badge bg-info bg-opacity-10 text-info border border-info border-opacity-25 py-1 px-2">
                    <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                    Embedding...
                </span>
            );
        }

        switch (doc.embedding_status) {
            case 'COMPLETED':
                return (
                    <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25 py-1 px-2" title={`${doc.embedded_chunks} chunks stored in ChromaDB`}>
                        <i className="bi bi-vector-pen me-1"></i>
                        {doc.embedded_chunks} vectors
                    </span>
                );
            case 'PROCESSING':
                return (
                    <span className="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 py-1 px-2">
                        <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                        Embedding
                    </span>
                );
            case 'PARTIAL':
                return (
                    <span className="badge bg-warning bg-opacity-10 text-dark border border-warning border-opacity-25 py-1 px-2" title={`${doc.embedded_chunks}/${doc.total_chunks} chunks embedded`}>
                        <i className="bi bi-pie-chart-fill me-1 text-warning"></i>
                        {doc.embedded_chunks}/{doc.total_chunks}
                    </span>
                );
            case 'FAILED':
                return (
                    <span className="badge bg-danger bg-opacity-10 text-danger border border-danger border-opacity-25 py-1 px-2" title={doc.embedding_error || 'Vector embedding generation failed'}>
                        <i className="bi bi-x-circle-fill me-1"></i>
                        Failed
                    </span>
                );
            default:
                return (
                    <span className="badge bg-secondary bg-opacity-10 text-secondary border py-1 px-2" title="Pending embedding generation">
                        <i className="bi bi-hourglass-split me-1"></i>
                        Pending
                    </span>
                );
        }
    };

    return (
        <div className="pb-5">
            {/* Page Header */}
            <div className="d-flex flex-column flex-md-row justify-content-between align-items-start align-items-md-center gap-3 mb-4">
                <div>
                    <h3 className="fw-bold text-dark mb-1 d-flex align-items-center gap-2">
                        <i className="bi bi-journal-bookmark-fill text-primary"></i> Knowledge Base & RAG Engine
                    </h3>
                    <p className="text-muted small mb-0">
                        Phase 3: ChromaDB Vector Embeddings (all-MiniLM-L6-v2), Cosine Similarity & RBAC Semantic Retrieval.
                    </p>
                </div>
                <div className="d-flex flex-wrap gap-2">
                    <Link to="/admin" className="btn btn-outline-secondary btn-sm d-flex align-items-center gap-1">
                        <i className="bi bi-arrow-left"></i> Dashboard
                    </Link>
                    <button 
                        onClick={() => {
                            setShowSearchModal(true);
                            setSearchResults(null);
                            setSearchError('');
                        }}
                        className="btn btn-outline-info btn-sm d-flex align-items-center gap-1"
                        title="Test live semantic similarity search with role filtering"
                    >
                        <i className="bi bi-search"></i> Semantic Search
                    </button>
                    <button 
                        onClick={handleOpenReconciliation}
                        className="btn btn-outline-warning btn-sm d-flex align-items-center gap-1"
                        title="Inspect and repair vector database discrepancies"
                    >
                        <i className="bi bi-database-check"></i> Vector DB Sync
                    </button>
                    <button 
                        onClick={handleGenerateAllEmbeddings}
                        className="btn btn-outline-success btn-sm d-flex align-items-center gap-1"
                        disabled={generatingEmbeddings}
                        title="Generate embeddings for all eligible pending chunks"
                    >
                        <i className={`bi bi-lightning-charge-fill ${generatingEmbeddings ? 'spin' : ''}`}></i> 
                        {generatingEmbeddings ? 'Embedding...' : 'Embed Pending'}
                    </button>
                    <button 
                        onClick={fetchData} 
                        className="btn btn-outline-primary btn-sm d-flex align-items-center gap-1"
                        disabled={loading}
                    >
                        <i className={`bi bi-arrow-clockwise ${loading ? 'spin' : ''}`}></i> Refresh
                    </button>
                    <button 
                        onClick={() => {
                            setShowUploadModal(true);
                            setUploadError('');
                        }}
                        className="btn btn-primary btn-sm d-flex align-items-center gap-1 shadow-sm"
                    >
                        <i className="bi bi-cloud-arrow-up-fill"></i> Upload Document
                    </button>
                </div>
            </div>

            {/* Alert Notifications */}
            {successMsg && (
                <div className="alert alert-success alert-dismissible fade show d-flex align-items-center justify-content-between py-2 mb-4" role="alert">
                    <div>
                        <i className="bi bi-check-circle-fill me-2"></i>
                        {successMsg}
                    </div>
                    <button type="button" className="btn-close py-0" onClick={() => setSuccessMsg('')}></button>
                </div>
            )}

            {error && (
                <div className="alert alert-danger alert-dismissible fade show d-flex align-items-center justify-content-between py-2 mb-4" role="alert">
                    <div>
                        <i className="bi bi-exclamation-triangle-fill me-2"></i>
                        {error}
                    </div>
                    <button type="button" className="btn-close py-0" onClick={() => setError('')}></button>
                </div>
            )}

            {/* KPI Metric Cards */}
            <div className="row g-3 mb-4">
                <div className="col-12 col-sm-6 col-xl-3">
                    <div className="card border-0 shadow-sm rounded-3 h-100 p-3 bg-white border-start border-primary border-4">
                        <div className="d-flex justify-content-between align-items-center">
                            <div>
                                <div className="text-muted small fw-semibold text-uppercase">Total Documents</div>
                                <h3 className="fw-bold text-dark mt-1 mb-0">{statusData?.overview?.total_documents ?? 0}</h3>
                                <div className="small text-muted mt-1">
                                    <span className="text-success fw-semibold">{statusData?.overview?.active_documents ?? 0} Active</span> | {statusData?.overview?.inactive_documents ?? 0} Inactive
                                </div>
                            </div>
                            <div className="bg-primary bg-opacity-10 text-primary p-3 rounded-circle">
                                <i className="bi bi-file-earmark-text-fill fs-4"></i>
                            </div>
                        </div>
                    </div>
                </div>

                <div className="col-12 col-sm-6 col-xl-3">
                    <div className="card border-0 shadow-sm rounded-3 h-100 p-3 bg-white border-start border-success border-4">
                        <div className="d-flex justify-content-between align-items-center">
                            <div>
                                <div className="text-muted small fw-semibold text-uppercase">Total Semantic Chunks</div>
                                <h3 className="fw-bold text-dark mt-1 mb-0">{statusData?.overview?.total_chunks ?? 0}</h3>
                                <div className="small text-muted mt-1">
                                    Stored across {statusData?.overview?.total_documents ?? 0} documents
                                </div>
                            </div>
                            <div className="bg-success bg-opacity-10 text-success p-3 rounded-circle">
                                <i className="bi bi-grid-3x3-gap-fill fs-4"></i>
                            </div>
                        </div>
                    </div>
                </div>

                <div className="col-12 col-sm-6 col-xl-3">
                    <div className="card border-0 shadow-sm rounded-3 h-100 p-3 bg-white border-start border-info border-4">
                        <div className="d-flex justify-content-between align-items-center">
                            <div>
                                <div className="text-muted small fw-semibold text-uppercase">Storage Consumed</div>
                                <h3 className="fw-bold text-dark mt-1 mb-0">{statusData?.overview?.total_storage_mb ?? 0} MB</h3>
                                <div className="small text-muted mt-1">
                                    Across {statusData?.overview?.total_versions ?? 0} total version snapshots
                                </div>
                            </div>
                            <div className="bg-info bg-opacity-10 text-info p-3 rounded-circle">
                                <i className="bi bi-hdd-network-fill fs-4"></i>
                            </div>
                        </div>
                    </div>
                </div>

                <div className="col-12 col-sm-6 col-xl-3">
                    <div className="card border-0 shadow-sm rounded-3 h-100 p-3 bg-white border-start border-warning border-4">
                        <div className="d-flex justify-content-between align-items-center">
                            <div>
                                <div className="text-muted small fw-semibold text-uppercase">RAG Pipeline Status</div>
                                <h3 className="fw-bold text-dark mt-1 mb-0 fs-5 text-truncate">
                                    <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25 px-2 py-1">
                                        <i className="bi bi-check-circle-fill me-1"></i> Phase 3 Vector Store
                                    </span>
                                </h3>
                                <div className="small text-muted mt-1">
                                    ChromaDB & Semantic Search Active
                                </div>
                            </div>
                            <div className="bg-warning bg-opacity-10 text-warning p-3 rounded-circle">
                                <i className="bi bi-cpu-fill fs-4"></i>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            {/* Phase 3: ChromaDB Vector Store & Embeddings Engine Overview */}
            <div className="card border-0 shadow-sm rounded-3 mb-4 bg-white overflow-hidden border-top border-primary border-3">
                <div className="card-body p-3">
                    <div className="row g-3 align-items-center">
                        <div className="col-12 col-md-3 border-end">
                            <div className="d-flex align-items-center gap-2">
                                <div className="bg-primary bg-opacity-10 text-primary p-2 rounded-3">
                                    <i className="bi bi-cpu-fill fs-5"></i>
                                </div>
                                <div>
                                    <div className="text-muted small" style={{ fontSize: '0.72rem' }}>EMBEDDING MODEL</div>
                                    <div className="fw-bold text-dark small text-truncate" title={vectorStats?.model_name || 'all-MiniLM-L6-v2'}>
                                        {vectorStats?.model_name || 'all-MiniLM-L6-v2'}
                                    </div>
                                    <span className="badge bg-light text-secondary border" style={{ fontSize: '0.65rem' }}>
                                        384 Dimensions • Cosine
                                    </span>
                                </div>
                            </div>
                        </div>

                        <div className="col-12 col-md-3 border-end">
                            <div className="d-flex align-items-center gap-2">
                                <div className="bg-success bg-opacity-10 text-success p-2 rounded-3">
                                    <i className="bi bi-database-fill-check fs-5"></i>
                                </div>
                                <div>
                                    <div className="text-muted small" style={{ fontSize: '0.72rem' }}>CHROMADB STORE</div>
                                    <div className="fw-bold text-dark small">
                                        {vectorStats?.vector_store?.total_vectors ?? 0} Vectors Active
                                    </div>
                                    <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25" style={{ fontSize: '0.65rem' }}>
                                        Collection: {vectorStats?.vector_store?.collection_name || 'gatevault_knowledge'}
                                    </span>
                                </div>
                            </div>
                        </div>

                        <div className="col-12 col-md-3 border-end">
                            <div className="d-flex align-items-center gap-2">
                                <div className="bg-info bg-opacity-10 text-info p-2 rounded-3">
                                    <i className="bi bi-pie-chart-fill fs-5"></i>
                                </div>
                                <div>
                                    <div className="text-muted small" style={{ fontSize: '0.72rem' }}>EMBEDDING COVERAGE</div>
                                    <div className="fw-bold text-dark small">
                                        {vectorStats?.chunks?.embedded ?? 0} / {vectorStats?.chunks?.total ?? 0} Chunks
                                    </div>
                                    <span className={`badge ${vectorStats?.chunks?.pending > 0 ? 'bg-warning bg-opacity-10 text-dark border border-warning' : 'bg-light text-muted border'}`} style={{ fontSize: '0.65rem' }}>
                                        {vectorStats?.chunks?.pending ?? 0} Pending • {vectorStats?.chunks?.failed ?? 0} Failed
                                    </span>
                                </div>
                            </div>
                        </div>

                        <div className="col-12 col-md-3 d-flex justify-content-md-end gap-2">
                            <button 
                                onClick={handleOpenReconciliation} 
                                className="btn btn-outline-secondary btn-sm d-flex align-items-center gap-1"
                                style={{ fontSize: '0.78rem' }}
                                title="Inspect and repair vector database discrepancies"
                            >
                                <i className="bi bi-arrow-repeat"></i> Reconcile
                            </button>
                            <button 
                                onClick={() => {
                                    setShowSearchModal(true);
                                    setSearchResults(null);
                                    setSearchError('');
                                }}
                                className="btn btn-outline-primary btn-sm d-flex align-items-center gap-1"
                                style={{ fontSize: '0.78rem' }}
                                title="Test live semantic similarity retrieval"
                            >
                                <i className="bi bi-search"></i> Test Search
                            </button>
                        </div>
                    </div>
                </div>
            </div>

            {/* Filter and Search Bar */}
            <div className="card border-0 shadow-sm rounded-3 mb-4 bg-white p-3">
                <div className="row g-2 align-items-center">
                    <div className="col-12 col-md-4">
                        <div className="input-group input-group-sm">
                            <span className="input-group-text bg-light border-end-0">
                                <i className="bi bi-search text-muted"></i>
                            </span>
                            <input 
                                type="text"
                                className="form-control bg-light border-start-0"
                                placeholder="Search title, description, or filename..."
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                            />
                            {searchQuery && (
                                <button className="btn btn-outline-secondary" onClick={() => setSearchQuery('')}>
                                    <i className="bi bi-x"></i>
                                </button>
                            )}
                        </div>
                    </div>

                    <div className="col-6 col-md-3">
                        <select 
                            className="form-select form-select-sm"
                            value={selectedCategory}
                            onChange={(e) => setSelectedCategory(e.target.value)}
                        >
                            <option value="">All Categories ({categories.length})</option>
                            {categories.map(c => (
                                <option key={c.id} value={c.id}>{c.name}</option>
                            ))}
                        </select>
                    </div>

                    <div className="col-3 col-md-2">
                        <select 
                            className="form-select form-select-sm"
                            value={selectedStatus}
                            onChange={(e) => setSelectedStatus(e.target.value)}
                        >
                            <option value="">All Statuses</option>
                            <option value="ACTIVE">ACTIVE</option>
                            <option value="INACTIVE">INACTIVE</option>
                            <option value="ARCHIVED">ARCHIVED</option>
                        </select>
                    </div>

                    <div className="col-3 col-md-2">
                        <select 
                            className="form-select form-select-sm"
                            value={selectedFormat}
                            onChange={(e) => setSelectedFormat(e.target.value)}
                        >
                            <option value="">All Formats</option>
                            <option value="PDF">PDF</option>
                            <option value="DOCX">DOCX</option>
                            <option value="TXT">TXT</option>
                        </select>
                    </div>

                    <div className="col-12 col-md-1 text-md-end text-muted small">
                        <strong>{filteredDocs.length}</strong> {filteredDocs.length === 1 ? 'doc' : 'docs'}
                    </div>
                </div>
            </div>

            {/* Documents Table */}
            <div className="card border-0 shadow-sm rounded-3 bg-white overflow-hidden">
                <div className="table-responsive">
                    <table className="table table-hover align-middle mb-0">
                        <thead className="table-light text-uppercase small" style={{ fontSize: '0.75rem', letterSpacing: '0.04em' }}>
                            <tr>
                                <th style={{ minWidth: '240px' }}>Document Details</th>
                                <th>Category</th>
                                <th>Format & Size</th>
                                <th>Permitted Roles</th>
                                <th>Status</th>
                                <th>Chunking Status</th>
                                <th>Vector Embeddings</th>
                                <th>Uploaded At</th>
                                <th className="text-end" style={{ minWidth: '210px' }}>Actions</th>
                            </tr>
                        </thead>
                        <tbody>
                            {loading ? (
                                <tr>
                                    <td colSpan="9" className="text-center py-5 text-muted">
                                        <div className="spinner-border spinner-border-sm text-primary me-2" role="status"></div>
                                        Loading Knowledge Base documents...
                                    </td>
                                </tr>
                            ) : filteredDocs.length === 0 ? (
                                <tr>
                                    <td colSpan="9" className="text-center py-5">
                                        <i className="bi bi-folder2-open display-6 text-muted d-block mb-2"></i>
                                        <span className="fw-semibold text-dark">No documents found</span>
                                        <p className="text-muted small mb-3">
                                            {searchQuery || selectedCategory || selectedStatus || selectedFormat 
                                                ? 'Try clearing your active search filters.'
                                                : 'Upload your first community policy, guard SOP, or resident manual.'}
                                        </p>
                                        <button 
                                            className="btn btn-primary btn-sm"
                                            onClick={() => setShowUploadModal(true)}
                                        >
                                            <i className="bi bi-cloud-arrow-up-fill me-1"></i> Upload Document
                                        </button>
                                    </td>
                                </tr>
                            ) : (
                                filteredDocs.map(doc => {
                                    const formatInfo = FORMAT_ICONS[doc.file_type] || { icon: 'bi-file-earmark', color: 'text-secondary' };
                                    const badgeClass = CATEGORY_COLORS[doc.category] || 'bg-secondary';
                                    const isProcessing = processingDocId === doc.id;
                                    const isEmbedding = embeddingDocId === doc.id;

                                    return (
                                        <tr key={doc.id}>
                                            <td>
                                                <div className="d-flex align-items-center gap-2">
                                                    <i className={`bi ${formatInfo.icon} ${formatInfo.color} fs-4`}></i>
                                                    <div>
                                                        <div className="fw-bold text-dark">{doc.title}</div>
                                                        <div className="text-muted small text-truncate" style={{ maxWidth: '260px' }}>
                                                            {doc.description || doc.original_filename}
                                                        </div>
                                                        {doc.processing_error && (
                                                            <div className="text-danger small mt-1" style={{ fontSize: '0.72rem' }}>
                                                                <i className="bi bi-info-circle me-1"></i>
                                                                {doc.processing_error}
                                                            </div>
                                                        )}
                                                        {doc.embedding_error && (
                                                            <div className="text-warning small mt-1" style={{ fontSize: '0.72rem' }}>
                                                                <i className="bi bi-exclamation-circle me-1"></i>
                                                                {doc.embedding_error}
                                                            </div>
                                                        )}
                                                    </div>
                                                </div>
                                            </td>
                                            <td>
                                                <span className={`badge ${badgeClass} text-white fw-semibold small py-1 px-2`}>
                                                    {doc.category_display}
                                                </span>
                                            </td>
                                            <td>
                                                <div className="small fw-semibold">{doc.file_type}</div>
                                                <div className="text-muted small">{formatBytes(doc.file_size)}</div>
                                            </td>
                                            <td>
                                                <div className="d-flex flex-wrap gap-1">
                                                    {(doc.allowed_roles || []).map(r => (
                                                        <span 
                                                            key={r} 
                                                            className={`badge ${
                                                                r === 'ADMIN' ? 'bg-danger bg-opacity-10 text-danger border border-danger border-opacity-25' :
                                                                r === 'GUARD' ? 'bg-warning bg-opacity-10 text-dark border border-warning border-opacity-25' :
                                                                'bg-success bg-opacity-10 text-success border border-success border-opacity-25'
                                                            }`}
                                                            style={{ fontSize: '0.68rem' }}
                                                        >
                                                            {r}
                                                        </span>
                                                    ))}
                                                </div>
                                            </td>
                                            <td>
                                                <span className={`badge ${
                                                    doc.status === 'ACTIVE' 
                                                        ? 'bg-success bg-opacity-10 text-success border border-success border-opacity-25' 
                                                        : 'bg-secondary bg-opacity-10 text-secondary border border-secondary border-opacity-25'
                                                }`}>
                                                    {doc.status}
                                                </span>
                                            </td>
                                            <td>
                                                {renderProcessingBadge(doc)}
                                            </td>
                                            <td>
                                                {renderEmbeddingBadge(doc)}
                                            </td>
                                            <td>
                                                <div className="small text-dark">{new Date(doc.created_at).toLocaleDateString()}</div>
                                                <div className="text-muted small">by {doc.uploaded_by_username || 'Admin'}</div>
                                            </td>
                                            <td className="text-end">
                                                <div className="btn-group btn-group-sm">
                                                    {/* Phase 3: Generate / Re-generate Vector Embeddings */}
                                                    <button 
                                                        className="btn btn-outline-success"
                                                        title={doc.embedding_status === 'COMPLETED' ? "Re-generate / Re-sync ChromaDB Embeddings" : "Generate ChromaDB Vector Embeddings"}
                                                        disabled={isEmbedding || doc.processing_status !== 'COMPLETED'}
                                                        onClick={() => handleEmbedDocument(doc, doc.embedding_status === 'COMPLETED')}
                                                    >
                                                        <i className={`bi bi-vector-pen ${isEmbedding ? 'spin' : ''}`}></i>
                                                    </button>
                                                    {/* Phase 2: Process Document Action */}
                                                    <button 
                                                        className="btn btn-outline-info"
                                                        title="Process / Re-chunk Document"
                                                        disabled={isProcessing}
                                                        onClick={() => handleProcessDocument(doc)}
                                                    >
                                                        <i className={`bi bi-cpu ${isProcessing ? 'spin' : ''}`}></i>
                                                    </button>
                                                    {/* Phase 2: Preview Chunks & Extracted Text */}
                                                    <button 
                                                        className="btn btn-outline-primary"
                                                        title="Preview Chunks & Text"
                                                        onClick={() => handleOpenPreview(doc)}
                                                    >
                                                        <i className="bi bi-eye"></i>
                                                    </button>
                                                    {/* Download */}
                                                    <button 
                                                        className="btn btn-outline-secondary"
                                                        title="Download Original File"
                                                        onClick={() => handleDownload(doc)}
                                                    >
                                                        <i className="bi bi-download"></i>
                                                    </button>
                                                    {/* Edit */}
                                                    <button 
                                                        className="btn btn-outline-dark"
                                                        title="Edit Metadata"
                                                        onClick={() => handleOpenEdit(doc)}
                                                    >
                                                        <i className="bi bi-pencil-square"></i>
                                                    </button>
                                                    {/* Delete */}
                                                    <button 
                                                        className="btn btn-outline-danger"
                                                        title="Deactivate or Delete"
                                                        onClick={() => {
                                                            setDeletingDoc(doc);
                                                            setIsPermanentDelete(false);
                                                        }}
                                                    >
                                                        <i className="bi bi-trash"></i>
                                                    </button>
                                                </div>
                                            </td>
                                        </tr>
                                    );
                                })
                            )}
                        </tbody>
                    </table>
                </div>
            </div>

            {/* PHASE 2: PREVIEW CHUNKS & EXTRACTED TEXT MODAL */}
            {previewDoc && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.5)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered modal-xl modal-dialog-scrollable">
                        <div className="modal-content rounded-3 shadow border-0">
                            <div className="modal-header border-bottom py-3">
                                <div>
                                    <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2 mb-1">
                                        <i className="bi bi-file-earmark-text text-primary"></i>
                                        {previewDoc.title}
                                    </h5>
                                    <div className="d-flex align-items-center gap-2 small text-muted">
                                        <span className="badge bg-light text-dark border">{previewDoc.file_type}</span>
                                        <span>•</span>
                                        <span>{previewData?.page_count ?? previewDoc.page_count ?? 1} pages</span>
                                        <span>•</span>
                                        <span>{previewData?.total_chunks ?? previewDoc.total_chunks ?? 0} semantic chunks</span>
                                        <span>•</span>
                                        <span>{previewData?.extracted_chars ?? previewDoc.extracted_chars ?? 0} chars extracted</span>
                                    </div>
                                </div>
                                <div className="d-flex align-items-center gap-2">
                                    <button 
                                        className="btn btn-outline-primary btn-sm d-flex align-items-center gap-1"
                                        disabled={processingDocId === previewDoc.id}
                                        onClick={() => handleProcessDocument(previewDoc)}
                                    >
                                        <i className={`bi bi-arrow-repeat ${processingDocId === previewDoc.id ? 'spin' : ''}`}></i>
                                        Re-process
                                    </button>
                                    <button type="button" className="btn-close" onClick={() => setPreviewDoc(null)}></button>
                                </div>
                            </div>

                            {/* Tabs Navigation */}
                            <div className="border-bottom px-4 pt-2 bg-light">
                                <ul className="nav nav-tabs border-0" role="tablist">
                                    <li className="nav-item">
                                        <button 
                                            className={`nav-link border-0 fw-semibold small ${activeTab === 'preview' ? 'active text-primary border-bottom border-primary border-2 bg-transparent' : 'text-muted'}`}
                                            onClick={() => setActiveTab('preview')}
                                        >
                                            <i className="bi bi-body-text me-1"></i> Cleaned Text Preview
                                        </button>
                                    </li>
                                    <li className="nav-item">
                                        <button 
                                            className={`nav-link border-0 fw-semibold small ${activeTab === 'chunks' ? 'active text-primary border-bottom border-primary border-2 bg-transparent' : 'text-muted'}`}
                                            onClick={() => setActiveTab('chunks')}
                                        >
                                            <i className="bi bi-grid-3x3-gap me-1"></i> Semantic Chunks Explorer ({chunksData?.count ?? previewDoc.total_chunks ?? 0})
                                        </button>
                                    </li>
                                </ul>
                            </div>

                            <div className="modal-body p-4" style={{ minHeight: '380px' }}>
                                {loadingPreview ? (
                                    <div className="text-center py-5 text-muted">
                                        <div className="spinner-border spinner-border-sm text-primary me-2" role="status"></div>
                                        Loading document extraction preview...
                                    </div>
                                ) : activeTab === 'preview' ? (
                                    /* Tab 1: Cleaned Text Preview */
                                    <div>
                                        <div className="d-flex justify-content-between align-items-center mb-2">
                                            <div className="fw-semibold small text-dark">
                                                Normalized Clean Text Output:
                                            </div>
                                            <div className="text-muted small">
                                                Showing safe text snippet ({previewData?.extracted_chars || 0} total chars)
                                            </div>
                                        </div>
                                        <div 
                                            className="p-3 bg-light rounded-3 border font-monospace text-dark"
                                            style={{ maxHeight: '420px', overflowY: 'auto', whiteSpace: 'pre-wrap', fontSize: '0.85rem', lineHeight: '1.6' }}
                                        >
                                            {previewData?.preview_snippet || previewDoc.cleaned_text_preview || 'No extracted text available. Click "Re-process" above to trigger extraction.'}
                                        </div>
                                    </div>
                                ) : (
                                    /* Tab 2: Chunks Explorer */
                                    <div>
                                        {(!chunksData || chunksData.results.length === 0) ? (
                                            <div className="text-center py-5 text-muted">
                                                <i className="bi bi-grid-3x3 display-6 d-block mb-2"></i>
                                                <span className="fw-semibold">No chunks generated yet</span>
                                                <p className="small mt-1">Click "Re-process" above to run the intelligent chunking pipeline.</p>
                                            </div>
                                        ) : (
                                            <div>
                                                <div className="d-flex justify-content-between align-items-center mb-3">
                                                    <span className="small text-muted">
                                                        Showing chunk <strong>{(chunksData.page - 1) * chunksData.page_size + 1}</strong> to <strong>{Math.min(chunksData.count, chunksData.page * chunksData.page_size)}</strong> of <strong>{chunksData.count}</strong>
                                                    </span>
                                                    <div className="btn-group btn-group-sm">
                                                        <button 
                                                            className="btn btn-outline-secondary" 
                                                            disabled={chunksData.page <= 1}
                                                            onClick={() => handleChunksPageChange(chunksData.page - 1)}
                                                        >
                                                            <i className="bi bi-chevron-left"></i> Prev
                                                        </button>
                                                        <span className="btn btn-light disabled text-dark fw-semibold">
                                                            {chunksData.page} / {chunksData.total_pages}
                                                        </span>
                                                        <button 
                                                            className="btn btn-outline-secondary" 
                                                            disabled={chunksData.page >= chunksData.total_pages}
                                                            onClick={() => handleChunksPageChange(chunksData.page + 1)}
                                                        >
                                                            Next <i className="bi bi-chevron-right"></i>
                                                        </button>
                                                    </div>
                                                </div>

                                                <div className="d-flex flex-column gap-3">
                                                    {chunksData.results.map(chunk => (
                                                        <div key={chunk.id} className="card border rounded-3 p-3 bg-white shadow-sm">
                                                            <div className="d-flex justify-content-between align-items-center mb-2">
                                                                <div className="d-flex align-items-center gap-2">
                                                                    <span className="badge bg-primary bg-opacity-10 text-primary border border-primary border-opacity-25 fw-bold">
                                                                        Chunk #{chunk.chunk_index + 1}
                                                                    </span>
                                                                    {chunk.page_number && (
                                                                        <span className="badge bg-secondary bg-opacity-10 text-secondary border">
                                                                            <i className="bi bi-file-earmark me-1"></i>
                                                                            Page {chunk.page_number}
                                                                        </span>
                                                                    )}
                                                                </div>
                                                                <div className="text-muted small">
                                                                    ~<strong>{chunk.token_count}</strong> tokens | <strong>{chunk.char_count}</strong> chars
                                                                </div>
                                                            </div>
                                                            <div 
                                                                className="p-2 bg-light rounded text-dark small"
                                                                style={{ whiteSpace: 'pre-wrap', lineHeight: '1.5', fontSize: '0.82rem' }}
                                                            >
                                                                {chunk.chunk_text}
                                                            </div>
                                                            {chunk.metadata && (
                                                                <details className="mt-2 text-muted" style={{ fontSize: '0.74rem' }}>
                                                                    <summary className="cursor-pointer text-primary">Metadata JSON Payload</summary>
                                                                    <pre className="mt-1 p-2 bg-dark text-light rounded font-monospace mb-0" style={{ fontSize: '0.7rem' }}>
                                                                        {JSON.stringify(chunk.metadata, null, 2)}
                                                                    </pre>
                                                                </details>
                                                            )}
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                            <div className="modal-footer border-top bg-light py-2">
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPreviewDoc(null)}>
                                    Close
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            )}

            {/* UPLOAD DOCUMENT MODAL */}
            {showUploadModal && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.5)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered modal-lg">
                        <div className="modal-content rounded-3 shadow border-0">
                            <form onSubmit={handleUploadSubmit}>
                                <div className="modal-header border-bottom py-3">
                                    <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2">
                                        <i className="bi bi-cloud-arrow-up text-primary"></i> Upload Knowledge Document
                                    </h5>
                                    <button type="button" className="btn-close" onClick={() => setShowUploadModal(false)}></button>
                                </div>
                                <div className="modal-body p-4">
                                    {uploadError && (
                                        <div className="alert alert-danger py-2 small mb-3">
                                            <i className="bi bi-exclamation-triangle-fill me-1"></i> {uploadError}
                                        </div>
                                    )}

                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark">
                                            Document Title <span className="text-danger">*</span>
                                        </label>
                                        <input 
                                            type="text" 
                                            className="form-control"
                                            placeholder="e.g. Courier Delivery Hours & Gate Access Policy"
                                            required
                                            value={uploadTitle}
                                            onChange={(e) => setUploadTitle(e.target.value)}
                                        />
                                    </div>

                                    <div className="row g-3 mb-3">
                                        <div className="col-12 col-md-6">
                                            <label className="form-label small fw-semibold text-dark">
                                                Category <span className="text-danger">*</span>
                                            </label>
                                            <select 
                                                className="form-select"
                                                value={uploadCategory}
                                                onChange={(e) => handleCategoryChange(e.target.value)}
                                                required
                                            >
                                                {categories.map(c => (
                                                    <option key={c.id} value={c.id}>{c.name}</option>
                                                ))}
                                            </select>
                                        </div>

                                        <div className="col-12 col-md-6">
                                            <label className="form-label small fw-semibold text-dark d-block">
                                                Permitted User Roles <span className="text-danger">*</span>
                                            </label>
                                            <div className="d-flex gap-3 pt-2">
                                                <div className="form-check">
                                                    <input 
                                                        className="form-check-input" 
                                                        type="checkbox" 
                                                        id="role-admin"
                                                        checked={true}
                                                        disabled
                                                    />
                                                    <label className="form-check-label small" htmlFor="role-admin">
                                                        Admin (Always)
                                                    </label>
                                                </div>
                                                <div className="form-check">
                                                    <input 
                                                        className="form-check-input" 
                                                        type="checkbox" 
                                                        id="role-guard"
                                                        checked={uploadRoles.includes('GUARD')}
                                                        onChange={() => toggleRole(uploadRoles, setUploadRoles, 'GUARD')}
                                                    />
                                                    <label className="form-check-label small" htmlFor="role-guard">
                                                        Security Guard
                                                    </label>
                                                </div>
                                                <div className="form-check">
                                                    <input 
                                                        className="form-check-input" 
                                                        type="checkbox" 
                                                        id="role-resident"
                                                        checked={uploadRoles.includes('RESIDENT')}
                                                        onChange={() => toggleRole(uploadRoles, setUploadRoles, 'RESIDENT')}
                                                    />
                                                    <label className="form-check-label small" htmlFor="role-resident">
                                                        Resident
                                                    </label>
                                                </div>
                                            </div>
                                        </div>
                                    </div>

                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark">Description</label>
                                        <textarea 
                                            className="form-control"
                                            rows="2"
                                            placeholder="Provide context regarding policies, effective dates, or key instructions..."
                                            value={uploadDescription}
                                            onChange={(e) => setUploadDescription(e.target.value)}
                                        ></textarea>
                                    </div>

                                    <div className="mb-2">
                                        <label className="form-label small fw-semibold text-dark">
                                            Document File (.pdf, .docx, .txt) <span className="text-danger">*</span>
                                        </label>
                                        <input 
                                            type="file" 
                                            className="form-control"
                                            accept=".pdf,.docx,.txt"
                                            required
                                            onChange={(e) => setUploadFile(e.target.files[0] || null)}
                                        />
                                        <div className="form-text small text-muted mt-1">
                                            Supported: PDF, Microsoft Word (DOCX), and Plain Text (TXT). Maximum file size: 15 MB. Validated via header magic bytes and automatically extracted into semantic chunks.
                                        </div>
                                    </div>
                                </div>
                                <div className="modal-footer border-top bg-light py-2">
                                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowUploadModal(false)}>
                                        Cancel
                                    </button>
                                    <button 
                                        type="submit" 
                                        className="btn btn-primary btn-sm px-3"
                                        disabled={uploading}
                                    >
                                        {uploading ? (
                                            <>
                                                <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                                                Validating, Extracting & Chunking...
                                            </>
                                        ) : (
                                            <>
                                                <i className="bi bi-cloud-arrow-up-fill me-1"></i> Upload & Process
                                            </>
                                        )}
                                    </button>
                                </div>
                            </form>
                        </div>
                    </div>
                </div>
            )}

            {/* EDIT DOCUMENT MODAL */}
            {editingDoc && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.5)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered modal-lg">
                        <div className="modal-content rounded-3 shadow border-0">
                            <form onSubmit={handleEditSubmit}>
                                <div className="modal-header border-bottom py-3">
                                    <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2">
                                        <i className="bi bi-pencil-square text-primary"></i> Edit Document Details
                                    </h5>
                                    <button type="button" className="btn-close" onClick={() => setEditingDoc(null)}></button>
                                </div>
                                <div className="modal-body p-4">
                                    {editError && (
                                        <div className="alert alert-danger py-2 small mb-3">
                                            <i className="bi bi-exclamation-triangle-fill me-1"></i> {editError}
                                        </div>
                                    )}

                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark">Document Title</label>
                                        <input 
                                            type="text" 
                                            className="form-control"
                                            required
                                            value={editTitle}
                                            onChange={(e) => setEditTitle(e.target.value)}
                                        />
                                    </div>

                                    <div className="row g-3 mb-3">
                                        <div className="col-12 col-md-6">
                                            <label className="form-label small fw-semibold text-dark">Category</label>
                                            <select 
                                                className="form-select"
                                                value={editCategory}
                                                onChange={(e) => setEditCategory(e.target.value)}
                                                required
                                            >
                                                {categories.map(c => (
                                                    <option key={c.id} value={c.id}>{c.name}</option>
                                                ))}
                                            </select>
                                        </div>

                                        <div className="col-12 col-md-6">
                                            <label className="form-label small fw-semibold text-dark">Status</label>
                                            <select 
                                                className="form-select"
                                                value={editStatus}
                                                onChange={(e) => setEditStatus(e.target.value)}
                                            >
                                                <option value="ACTIVE">ACTIVE (Available for RAG)</option>
                                                <option value="INACTIVE">INACTIVE (Deactivated)</option>
                                                <option value="ARCHIVED">ARCHIVED (Historical)</option>
                                            </select>
                                        </div>
                                    </div>

                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark d-block">Permitted User Roles</label>
                                        <div className="d-flex gap-3 pt-1">
                                            <div className="form-check">
                                                <input className="form-check-input" type="checkbox" checked={true} disabled />
                                                <label className="form-check-label small">Admin (Always)</label>
                                            </div>
                                            <div className="form-check">
                                                <input 
                                                    className="form-check-input" 
                                                    type="checkbox" 
                                                    checked={editRoles.includes('GUARD')}
                                                    onChange={() => toggleRole(editRoles, setEditRoles, 'GUARD')}
                                                />
                                                <label className="form-check-label small">Security Guard</label>
                                            </div>
                                            <div className="form-check">
                                                <input 
                                                    className="form-check-input" 
                                                    type="checkbox" 
                                                    checked={editRoles.includes('RESIDENT')}
                                                    onChange={() => toggleRole(editRoles, setEditRoles, 'RESIDENT')}
                                                />
                                                <label className="form-check-label small">Resident</label>
                                            </div>
                                        </div>
                                    </div>

                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark">Description</label>
                                        <textarea 
                                            className="form-control"
                                            rows="2"
                                            value={editDescription}
                                            onChange={(e) => setEditDescription(e.target.value)}
                                        ></textarea>
                                    </div>

                                    <div className="mb-2">
                                        <label className="form-label small fw-semibold text-dark">
                                            Replace Document File (Optional - Increments Version)
                                        </label>
                                        <input 
                                            type="file" 
                                            className="form-control"
                                            accept=".pdf,.docx,.txt"
                                            onChange={(e) => setEditFile(e.target.files[0] || null)}
                                        />
                                        <div className="form-text small text-muted">
                                            Current version: v{editingDoc.version_count} ({editingDoc.original_filename}). Uploading a replacement will archive the current version and re-chunk.
                                        </div>
                                    </div>
                                </div>
                                <div className="modal-footer border-top bg-light py-2">
                                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditingDoc(null)}>
                                        Cancel
                                    </button>
                                    <button type="submit" className="btn btn-primary btn-sm px-3" disabled={updating}>
                                        {updating ? 'Saving...' : 'Save Changes'}
                                    </button>
                                </div>
                            </form>
                        </div>
                    </div>
                </div>
            )}

            {/* DELETE / DEACTIVATE MODAL */}
            {deletingDoc && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.5)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered">
                        <div className="modal-content rounded-3 shadow border-0">
                            <form onSubmit={handleDeleteSubmit}>
                                <div className="modal-header border-bottom py-3">
                                    <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2">
                                        <i className="bi bi-trash text-danger"></i> Remove Knowledge Document
                                    </h5>
                                    <button type="button" className="btn-close" onClick={() => setDeletingDoc(null)}></button>
                                </div>
                                <div className="modal-body p-4">
                                    <p className="text-dark mb-2">
                                        Are you sure you want to remove <strong>"{deletingDoc.title}"</strong>?
                                    </p>
                                    <p className="text-muted small mb-3">
                                        Deactivating hides this document from residents and guards while preserving historical version logs.
                                    </p>

                                    <div className="form-check p-2 bg-light rounded border">
                                        <input 
                                            className="form-check-input ms-0 me-2" 
                                            type="checkbox" 
                                            id="perm-del"
                                            checked={isPermanentDelete}
                                            onChange={(e) => setIsPermanentDelete(e.target.checked)}
                                        />
                                        <label className="form-check-label small text-danger fw-semibold" htmlFor="perm-del">
                                            Permanently delete file and purge database records
                                        </label>
                                    </div>
                                </div>
                                <div className="modal-footer border-top bg-light py-2">
                                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setDeletingDoc(null)}>
                                        Cancel
                                    </button>
                                    <button 
                                        type="submit" 
                                        className={`btn ${isPermanentDelete ? 'btn-danger' : 'btn-warning'} btn-sm px-3`}
                                        disabled={deleting}
                                    >
                                        {deleting ? 'Processing...' : (isPermanentDelete ? 'Permanently Delete' : 'Deactivate Document')}
                                    </button>
                                </div>
                            </form>
                        </div>
                    </div>
                </div>
            )}

            {/* PHASE 3: LIVE SEMANTIC SEARCH TESTER MODAL */}
            {showSearchModal && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.55)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered modal-lg modal-dialog-scrollable">
                        <div className="modal-content rounded-3 shadow border-0">
                            <div className="modal-header border-bottom py-3 bg-light">
                                <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2">
                                    <i className="bi bi-search text-primary"></i> Live Semantic Similarity Search (Phase 3)
                                </h5>
                                <button type="button" className="btn-close" onClick={() => setShowSearchModal(false)}></button>
                            </div>
                            <div className="modal-body p-4">
                                <form onSubmit={handleExecuteSearch} className="mb-4">
                                    <div className="mb-3">
                                        <label className="form-label small fw-semibold text-dark">
                                            Natural Language Question or Procedural Query <span className="text-danger">*</span>
                                        </label>
                                        <div className="input-group">
                                            <input 
                                                type="text" 
                                                className="form-control"
                                                placeholder="e.g. What is the courier check-in procedure at Tower Gate?"
                                                value={searchPrompt}
                                                onChange={(e) => setSearchPrompt(e.target.value)}
                                                autoFocus
                                            />
                                            <button 
                                                type="submit" 
                                                className="btn btn-primary px-4 d-flex align-items-center gap-1"
                                                disabled={searching || !searchPrompt.trim()}
                                            >
                                                {searching ? (
                                                    <>
                                                        <span className="spinner-border spinner-border-sm" role="status"></span>
                                                        Searching...
                                                    </>
                                                ) : (
                                                    <>
                                                        <i className="bi bi-search"></i> Search Vectors
                                                    </>
                                                )}
                                            </button>
                                        </div>
                                    </div>

                                    <div className="row g-2">
                                        <div className="col-12 col-md-6">
                                            <label className="form-label small text-muted">Category Scope (Optional)</label>
                                            <select 
                                                className="form-select form-select-sm"
                                                value={searchCategoryFilter}
                                                onChange={(e) => setSearchCategoryFilter(e.target.value)}
                                            >
                                                <option value="">All Knowledge Categories</option>
                                                {categories.map(c => (
                                                    <option key={c.id} value={c.id}>{c.name}</option>
                                                ))}
                                            </select>
                                        </div>
                                        <div className="col-6 col-md-3">
                                            <label className="form-label small text-muted">Top K Matches: {searchTopK}</label>
                                            <input 
                                                type="range" 
                                                className="form-range" 
                                                min="1" 
                                                max="15" 
                                                step="1"
                                                value={searchTopK}
                                                onChange={(e) => setSearchTopK(Number(e.target.value))}
                                            />
                                        </div>
                                        <div className="col-6 col-md-3">
                                            <label className="form-label small text-muted">Min Similarity: {Math.round(searchMinSim * 100)}%</label>
                                            <input 
                                                type="range" 
                                                className="form-range" 
                                                min="0.0" 
                                                max="0.8" 
                                                step="0.05"
                                                value={searchMinSim}
                                                onChange={(e) => setSearchMinSim(Number(e.target.value))}
                                            />
                                        </div>
                                    </div>
                                </form>

                                {searchError && (
                                    <div className="alert alert-danger py-2 small mb-3">
                                        <i className="bi bi-exclamation-triangle-fill me-1"></i> {searchError}
                                    </div>
                                )}

                                {/* Search Results */}
                                {searchResults && (
                                    <div>
                                        <div className="d-flex justify-content-between align-items-center mb-3">
                                            <h6 className="fw-bold text-dark mb-0">
                                                Retrieved Chunks ({searchResults.count})
                                            </h6>
                                            <span className="badge bg-light text-secondary border">
                                                Role Filter: {searchResults.user_role || 'ADMIN'}
                                            </span>
                                        </div>

                                        {searchResults.count === 0 ? (
                                            <div className="text-center py-4 text-muted bg-light rounded border">
                                                <i className="bi bi-search display-6 d-block mb-2 text-secondary opacity-50"></i>
                                                No relevant document chunks found matching query criteria.
                                            </div>
                                        ) : (
                                            <div className="d-flex flex-column gap-3">
                                                {searchResults.results.map((hit, idx) => (
                                                    <div key={hit.vector_id || idx} className="card border shadow-none bg-light p-3">
                                                        <div className="d-flex justify-content-between align-items-start mb-2">
                                                            <div>
                                                                <span className="badge bg-primary me-2">#{idx + 1}</span>
                                                                <span className="fw-bold text-dark">{hit.document_title}</span>
                                                                <span className="text-muted small ms-2">
                                                                    ({hit.category_display || hit.category})
                                                                </span>
                                                            </div>
                                                            <div className="d-flex align-items-center gap-2">
                                                                <span className="badge bg-success bg-opacity-10 text-success border border-success border-opacity-25">
                                                                    Similarity: {Math.round(hit.similarity_score * 100)}%
                                                                </span>
                                                                <span className="badge bg-secondary bg-opacity-10 text-secondary border">
                                                                    Pg {hit.page_number}
                                                                </span>
                                                            </div>
                                                        </div>
                                                        <p className="text-dark small mb-2 font-monospace bg-white p-2 rounded border" style={{ whiteSpace: 'pre-wrap', maxHeight: '180px', overflowY: 'auto' }}>
                                                            {hit.chunk_text}
                                                        </p>
                                                        <div className="d-flex justify-content-between align-items-center text-muted small" style={{ fontSize: '0.72rem' }}>
                                                            <span>Vector ID: <code>{hit.vector_id}</code></span>
                                                            <span>Permitted: {(hit.allowed_roles || []).join(', ')}</span>
                                                        </div>
                                                    </div>
                                                ))}
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                            <div className="modal-footer border-top bg-light py-2">
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowSearchModal(false)}>
                                    Close
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            )}

            {/* PHASE 3: VECTOR DB RECONCILIATION MODAL */}
            {showReconcileModal && (
                <div className="modal show d-block" style={{ backgroundColor: 'rgba(0,0,0,0.55)', zIndex: 1055 }}>
                    <div className="modal-dialog modal-dialog-centered modal-lg">
                        <div className="modal-content rounded-3 shadow border-0">
                            <div className="modal-header border-bottom py-3 bg-light">
                                <h5 className="modal-title fw-bold text-dark d-flex align-items-center gap-2">
                                    <i className="bi bi-database-check text-warning"></i> ChromaDB & SQL Synchronization Reconciliation
                                </h5>
                                <button type="button" className="btn-close" onClick={() => setShowReconcileModal(false)}></button>
                            </div>
                            <div className="modal-body p-4">
                                {loadingReconcile ? (
                                    <div className="text-center py-5">
                                        <div className="spinner-border text-primary mb-2" role="status"></div>
                                        <p className="text-muted small mb-0">Inspecting SQL chunks against ChromaDB vectors...</p>
                                    </div>
                                ) : reconcileReport ? (
                                    <div>
                                        <div className="row g-3 mb-4">
                                            <div className="col-12 col-sm-6">
                                                <div className="p-3 bg-light rounded border">
                                                    <div className="text-muted small fw-semibold text-uppercase">SQL COMPLETED CHUNKS</div>
                                                    <h3 className="fw-bold text-dark mt-1 mb-0">{reconcileReport.sql_completed_chunks_count}</h3>
                                                    <div className="small text-muted mt-1">Expected in ChromaDB</div>
                                                </div>
                                            </div>
                                            <div className="col-12 col-sm-6">
                                                <div className="p-3 bg-light rounded border">
                                                    <div className="text-muted small fw-semibold text-uppercase">CHROMADB COLLECTION VECTORS</div>
                                                    <h3 className="fw-bold text-dark mt-1 mb-0">{reconcileReport.chroma_total_vectors_count}</h3>
                                                    <div className="small text-muted mt-1">Stored in gatevault_knowledge</div>
                                                </div>
                                            </div>
                                        </div>

                                        <div className={`alert ${reconcileReport.in_sync ? 'alert-success' : 'alert-warning'} d-flex align-items-center gap-2 py-3 mb-4`}>
                                            <i className={`bi ${reconcileReport.in_sync ? 'bi-check-circle-fill fs-4' : 'bi-exclamation-triangle-fill fs-4'}`}></i>
                                            <div>
                                                <div className="fw-bold">
                                                    {reconcileReport.in_sync ? 'ChromaDB and SQL Database are 100% In Sync' : 'Discrepancies Detected between Database & Vector Store'}
                                                </div>
                                                <div className="small mt-1">
                                                    Missing in Vector Store: <strong>{reconcileReport.missing_in_vector_store_count}</strong> • Orphan Vectors in ChromaDB: <strong>{reconcileReport.orphan_in_vector_store_count}</strong>
                                                </div>
                                            </div>
                                        </div>

                                        {reconcileReport.orphan_in_vector_store_count > 0 && (
                                            <div className="mb-3">
                                                <h6 className="small fw-bold text-danger">Sample Orphan Vector IDs (To be purged):</h6>
                                                <div className="bg-light p-2 rounded border small font-monospace text-muted" style={{ maxHeight: '100px', overflowY: 'auto' }}>
                                                    {reconcileReport.orphan_in_vector_store_ids?.join(', ') || 'None'}
                                                </div>
                                            </div>
                                        )}

                                        {reconcileReport.missing_in_vector_store_count > 0 && (
                                            <div className="mb-3">
                                                <h6 className="small fw-bold text-warning">Sample Missing Chunk IDs (To be re-embedded):</h6>
                                                <div className="bg-light p-2 rounded border small font-monospace text-muted" style={{ maxHeight: '100px', overflowY: 'auto' }}>
                                                    {reconcileReport.missing_in_vector_store_ids?.join(', ') || 'None'}
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                ) : (
                                    <div className="text-center py-4 text-muted">No report data loaded.</div>
                                )}
                            </div>
                            <div className="modal-footer border-top bg-light py-2 justify-content-between">
                                <button 
                                    type="button" 
                                    className="btn btn-outline-secondary btn-sm"
                                    onClick={handleOpenReconciliation}
                                    disabled={loadingReconcile || syncingReconcile}
                                >
                                    <i className="bi bi-arrow-clockwise me-1"></i> Re-check
                                </button>
                                <div className="d-flex gap-2">
                                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowReconcileModal(false)}>
                                        Close
                                    </button>
                                    <button 
                                        type="button" 
                                        className="btn btn-warning btn-sm d-flex align-items-center gap-1"
                                        disabled={loadingReconcile || syncingReconcile || reconcileReport?.in_sync}
                                        onClick={handleSyncReconciliation}
                                    >
                                        {syncingReconcile ? (
                                            <>
                                                <span className="spinner-border spinner-border-sm me-1" role="status"></span>
                                                Repairing Vector Sync...
                                            </>
                                        ) : (
                                            <>
                                                <i className="bi bi-tools"></i> Repair & Sync ChromaDB
                                            </>
                                        )}
                                    </button>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default AdminKnowledgeBase;
