import axiosInstance from '../api/axiosInstance';

/**
 * GateVault RAG Chat API Service (Phase 4, Chunk 5)
 * Encapsulates all backend conversation and message management endpoints.
 * Employs standard error parsing and defensive fallbacks.
 */
export const ragChatService = {
    /**
     * Lists chat conversations for the authenticated user with optional status filter.
     * @param {string|null} status - 'ACTIVE', 'ARCHIVED', or null (all)
     * @param {number} page - page number (default: 1)
     */
    async listConversations(status = null, page = 1) {
        const params = {};
        if (status) params.status = status;
        if (page > 1) params.page = page;

        try {
            const res = await axiosInstance.get('rag/conversations/', { params });
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to fetch conversations.');
        }
    },

    /**
     * Creates a new conversation session.
     * @param {string} title - conversation title (default: 'New Conversation')
     */
    async createConversation(title = 'New Conversation') {
        try {
            const res = await axiosInstance.post('rag/conversations/', { title });
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to create new conversation.');
        }
    },

    /**
     * Retrieves conversation details by ID.
     * @param {number|string} id - conversation ID
     */
    async getConversation(id) {
        try {
            const res = await axiosInstance.get(`rag/conversations/${id}/`);
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to retrieve conversation.');
        }
    },

    /**
     * Permanently deletes a conversation and all its messages.
     * @param {number|string} id - conversation ID
     */
    async deleteConversation(id) {
        try {
            const res = await axiosInstance.delete(`rag/conversations/${id}/`);
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to delete conversation.');
        }
    },

    /**
     * Archives an active conversation.
     * @param {number|string} id - conversation ID
     */
    async archiveConversation(id) {
        try {
            const res = await axiosInstance.post(`rag/conversations/${id}/archive/`);
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to archive conversation.');
        }
    },

    /**
     * Retrieves messages for a specific conversation in chronological order.
     * @param {number|string} conversationId - conversation ID
     * @param {number} page - page number (default: 1)
     */
    async listMessages(conversationId, page = 1) {
        const params = {};
        if (page > 1) params.page = page;

        try {
            const res = await axiosInstance.get(`rag/conversations/${conversationId}/messages/`, { params });
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to load conversation messages.');
        }
    },

    /**
     * Posts a new user question to the conversation and returns the grounded AI answer.
     * @param {number|string} conversationId - conversation ID
     * @param {string} message - user question (1-1000 characters)
     */
    async sendMessage(conversationId, message) {
        try {
            const res = await axiosInstance.post(`rag/conversations/${conversationId}/messages/`, {
                message: message.trim()
            });
            return res.data;
        } catch (err) {
            throw this._parseError(err, 'Failed to send message.');
        }
    },

    /**
     * Helper to extract standardized error messages and HTTP status codes.
     */
    _parseError(err, fallbackMessage) {
        const status = err.response?.status;
        const data = err.response?.data;
        let message = data?.error || data?.detail || fallbackMessage;
        let errorCode = data?.error_code || null;

        if (status === 401) {
            message = 'Your session has expired. Please log in again.';
        } else if (status === 404) {
            message = 'The requested conversation was not found or is inaccessible.';
        } else if (status === 429) {
            message = data?.error || 'Rate limit exceeded. Please wait a moment before asking another question.';
            errorCode = 'RATE_LIMIT_EXCEEDED';
        } else if (status === 504) {
            message = 'The AI assistant request timed out. Please retry in a few moments.';
            errorCode = 'TIMEOUT';
        } else if (status === 503) {
            message = 'The AI service is currently unavailable or undergoing maintenance.';
            errorCode = 'SERVICE_UNAVAILABLE';
        } else if (status === 502) {
            message = 'Upstream AI model communication failed. Please retry.';
            errorCode = 'BAD_GATEWAY';
        }

        const customError = new Error(message);
        customError.status = status;
        customError.errorCode = errorCode;
        customError.originalData = data;
        return customError;
    }
};

export default ragChatService;
