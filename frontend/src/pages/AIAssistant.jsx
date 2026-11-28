import React, { useState, useEffect, useContext, useCallback } from 'react';
import { AuthContext } from '../context/AuthContext';
import ragChatService from '../services/ragChatService';
import ChatSidebar from '../components/ai-assistant/ChatSidebar';
import ChatHeader from '../components/ai-assistant/ChatHeader';
import ChatMessageList from '../components/ai-assistant/ChatMessageList';
import ChatInput from '../components/ai-assistant/ChatInput';
import DeleteConversationDialog from '../components/ai-assistant/DeleteConversationDialog';

/**
 * Dedicated GateVault AI Assistant Page (Phase 4, Chunk 5)
 * Combines conversational knowledge retrieval, multi-turn dialogue,
 * verified citations, and persistent session management.
 */
const AIAssistant = () => {
    const { user } = useContext(AuthContext);
    const userRole = user?.role || 'RESIDENT';

    // Conversation State
    const [conversations, setConversations] = useState([]);
    const [activeConversationId, setActiveConversationId] = useState(null);
    const [filterStatus, setFilterStatus] = useState('ACTIVE');
    const [loadingList, setLoadingList] = useState(true);
    const [creatingNew, setCreatingNew] = useState(false);

    // Messages State
    const [messages, setMessages] = useState([]);
    const [loadingMessages, setLoadingMessages] = useState(false);
    const [generatingAnswer, setGeneratingAnswer] = useState(false);
    const [errorMessage, setErrorMessage] = useState(null);
    const [lastFailedQuery, setLastFailedQuery] = useState('');

    // UI & Modal State
    const [isSidebarOpenMobile, setIsSidebarOpenMobile] = useState(false);
    const [deletingConv, setDeletingConv] = useState(null);
    const [isDeleting, setIsDeleting] = useState(false);

    const activeConversation = conversations.find((c) => c.id === activeConversationId) || null;

    /**
     * Load conversation sessions from backend.
     */
    const loadConversations = useCallback(async (autoSelectFirst = false, preferredId = null) => {
        try {
            setLoadingList(true);
            const data = await ragChatService.listConversations(filterStatus);
            const results = data.results || [];
            setConversations(results);

            if (results.length > 0) {
                if (preferredId && results.some((c) => c.id === preferredId)) {
                    setActiveConversationId(preferredId);
                } else if (autoSelectFirst || !activeConversationId || !results.some((c) => c.id === activeConversationId)) {
                    setActiveConversationId(results[0].id);
                }
            } else {
                setActiveConversationId(null);
                setMessages([]);
            }
        } catch (err) {
            console.error('Failed to load conversations', err);
            setErrorMessage(err.message || 'Unable to connect to AI Assistant conversation service.');
        } finally {
            setLoadingList(false);
        }
    }, [filterStatus, activeConversationId]);

    // Initial load and filter changes
    useEffect(() => {
        loadConversations(true);
    }, [filterStatus]);

    /**
     * Load messages whenever active conversation changes.
     */
    useEffect(() => {
        if (!activeConversationId) {
            setMessages([]);
            return;
        }

        const fetchMessages = async () => {
            try {
                setLoadingMessages(true);
                setErrorMessage(null);
                const data = await ragChatService.listMessages(activeConversationId);
                setMessages(data.results || []);
            } catch (err) {
                console.error('Failed to load messages', err);
                setErrorMessage(err.message || 'Could not load conversation messages.');
            } finally {
                setLoadingMessages(false);
            }
        };

        fetchMessages();
    }, [activeConversationId]);

    /**
     * Start a new conversation session.
     */
    const handleNewChat = async () => {
        if (creatingNew) return;
        try {
            setCreatingNew(true);
            setErrorMessage(null);
            const res = await ragChatService.createConversation('New Conversation');
            const newConv = res.conversation;

            setConversations((prev) => [newConv, ...prev]);
            setActiveConversationId(newConv.id);
            setMessages([]);
            setIsSidebarOpenMobile(false);
        } catch (err) {
            console.error('Failed to create new conversation', err);
            setErrorMessage(err.message || 'Could not initiate a new chat session.');
        } finally {
            setCreatingNew(false);
        }
    };

    /**
     * Post a user message and receive grounded answer.
     */
    const handleSendMessage = async (queryText) => {
        if (!queryText.trim() || generatingAnswer) return;

        let currentConvId = activeConversationId;
        setErrorMessage(null);
        setLastFailedQuery('');

        // If no active conversation exists, create one on the fly first
        if (!currentConvId) {
            try {
                setCreatingNew(true);
                const res = await ragChatService.createConversation('New Conversation');
                const newConv = res.conversation;
                currentConvId = newConv.id;
                setConversations((prev) => [newConv, ...prev]);
                setActiveConversationId(newConv.id);
            } catch (err) {
                setErrorMessage('Failed to start conversation. Please try again.');
                setCreatingNew(false);
                return;
            } finally {
                setCreatingNew(false);
            }
        }

        // 1. Optimistically append user message to UI
        const tempUserMessage = {
            id: `temp_${Date.now()}`,
            sender_type: 'USER',
            content: queryText,
            created_at: new Date().toISOString()
        };
        setMessages((prev) => [...prev, tempUserMessage]);
        setGeneratingAnswer(true);

        try {
            // 2. Call backend conversation endpoint
            const res = await ragChatService.sendMessage(currentConvId, queryText);

            if (res.success) {
                const assistantMsg = {
                    id: res.assistant_message.id,
                    sender_type: 'ASSISTANT',
                    content: res.assistant_message.content,
                    grounded: res.assistant_message.grounded,
                    insufficient_context: res.assistant_message.insufficient_context,
                    sources: res.assistant_message.sources || [],
                    model_name: res.assistant_message.model_name,
                    usage: res.assistant_message.usage,
                    created_at: new Date().toISOString()
                };

                // Replace temp user message with real ID and append assistant message
                setMessages((prev) => [
                    ...prev.filter((m) => m.id !== tempUserMessage.id),
                    {
                        id: res.user_message.id,
                        sender_type: 'USER',
                        content: res.user_message.content,
                        created_at: tempUserMessage.created_at
                    },
                    assistantMsg
                ]);

                // Update conversation title / last message timestamp in list
                setConversations((prev) =>
                    prev.map((c) => {
                        if (c.id === currentConvId) {
                            return {
                                ...c,
                                title: c.title === 'New Conversation' ? queryText.slice(0, 45) + (queryText.length > 45 ? '...' : '') : c.title,
                                last_message_at: new Date().toISOString(),
                                messages_count: (c.messages_count || 0) + 2
                            };
                        }
                        return c;
                    })
                );
            } else {
                setErrorMessage(res.error || 'The assistant could not complete your request.');
                setLastFailedQuery(queryText);
            }
        } catch (err) {
            console.error('Failed to generate answer', err);
            setErrorMessage(err.message || 'AI generation failed.');
            setLastFailedQuery(queryText);
        } finally {
            setGeneratingAnswer(false);
        }
    };

    /**
     * Retry last failed message query.
     */
    const handleRetry = () => {
        if (lastFailedQuery) {
            handleSendMessage(lastFailedQuery);
        }
    };

    /**
     * Archive conversation.
     */
    const handleArchiveConversation = async (convToArchive) => {
        const target = convToArchive || activeConversation;
        if (!target) return;

        try {
            await ragChatService.archiveConversation(target.id);
            setConversations((prev) =>
                prev.map((c) => (c.id === target.id ? { ...c, status: 'ARCHIVED' } : c))
            );
        } catch (err) {
            console.error('Failed to archive conversation', err);
            setErrorMessage(err.message || 'Could not archive conversation.');
        }
    };

    /**
     * Delete conversation confirmation and execution.
     */
    const handleDeleteClick = (convToDelete) => {
        setDeletingConv(convToDelete || activeConversation);
    };

    const confirmDelete = async () => {
        if (!deletingConv) return;
        try {
            setIsDeleting(true);
            await ragChatService.deleteConversation(deletingConv.id);
            const remaining = conversations.filter((c) => c.id !== deletingConv.id);
            setConversations(remaining);

            if (activeConversationId === deletingConv.id) {
                if (remaining.length > 0) {
                    setActiveConversationId(remaining[0].id);
                } else {
                    setActiveConversationId(null);
                    setMessages([]);
                }
            }
            setDeletingConv(null);
        } catch (err) {
            console.error('Failed to delete conversation', err);
            setErrorMessage(err.message || 'Could not delete conversation.');
        } finally {
            setIsDeleting(false);
        }
    };

    return (
        <div className="card border-0 shadow-sm rounded-3 overflow-hidden bg-white" style={{ height: 'calc(100vh - 120px)', minHeight: '560px' }}>
            <div className="d-flex h-100 overflow-hidden">
                {/* Conversation History Sidebar */}
                <ChatSidebar
                    conversations={conversations}
                    activeId={activeConversationId}
                    onSelectConversation={(id) => {
                        setActiveConversationId(id);
                        setIsSidebarOpenMobile(false);
                    }}
                    onNewChat={handleNewChat}
                    onArchiveConversation={handleArchiveConversation}
                    onDeleteConversation={handleDeleteClick}
                    loadingList={loadingList}
                    creatingNew={creatingNew}
                    isOpenMobile={isSidebarOpenMobile}
                    onCloseMobile={() => setIsSidebarOpenMobile(false)}
                    filterStatus={filterStatus}
                    setFilterStatus={setFilterStatus}
                />

                {/* Main Chat Panel */}
                <div className="d-flex flex-column flex-grow-1 h-100 overflow-hidden bg-main">
                    {/* Header */}
                    <ChatHeader
                        conversation={activeConversation}
                        onToggleSidebar={() => setIsSidebarOpenMobile(!isSidebarOpenMobile)}
                        onNewChat={handleNewChat}
                        onArchive={() => handleArchiveConversation(activeConversation)}
                        onDelete={() => handleDeleteClick(activeConversation)}
                        creatingNew={creatingNew}
                    />

                    {/* Messages Body */}
                    <ChatMessageList
                        messages={messages}
                        loadingMessages={loadingMessages}
                        generating={generatingAnswer}
                        userRole={userRole}
                        onSelectPrompt={(promptText) => handleSendMessage(promptText)}
                        errorMessage={errorMessage}
                        onRetry={lastFailedQuery ? handleRetry : null}
                        lastFailedQuery={lastFailedQuery}
                    />

                    {/* Message Input */}
                    <ChatInput
                        onSendMessage={handleSendMessage}
                        disabled={generatingAnswer || loadingMessages}
                        isArchived={activeConversation?.status === 'ARCHIVED'}
                        initialValue={lastFailedQuery}
                    />
                </div>
            </div>

            {/* Permanent Deletion Confirmation Modal */}
            <DeleteConversationDialog
                isOpen={!!deletingConv}
                conversationTitle={deletingConv?.title}
                onConfirm={confirmDelete}
                onCancel={() => setDeletingConv(null)}
                deleting={isDeleting}
            />
        </div>
    );
};

export default AIAssistant;
