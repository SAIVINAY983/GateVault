import { test, describe } from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';

// Load and inspect the source files directly to test component contracts, exports, and logic
const ROOT_DIR = path.resolve('.');
const FRONTEND_DIR = path.join(ROOT_DIR, 'frontend');
const SRC_DIR = path.join(FRONTEND_DIR, 'src');

describe('GateVault RAG - Phase 4 Chunk 5: AI Assistant Frontend Test Suite', () => {

    describe('1. Service Layer (ragChatService.js)', () => {
        const servicePath = path.join(SRC_DIR, 'services', 'ragChatService.js');

        test('ragChatService file exists and exports all required methods', () => {
            assert.ok(fs.existsSync(servicePath), 'ragChatService.js should exist');
            const content = fs.readFileSync(servicePath, 'utf8');

            assert.ok(content.includes('listConversations'), 'must support listConversations');
            assert.ok(content.includes('createConversation'), 'must support createConversation');
            assert.ok(content.includes('getConversation'), 'must support getConversation');
            assert.ok(content.includes('deleteConversation'), 'must support deleteConversation');
            assert.ok(content.includes('archiveConversation'), 'must support archiveConversation');
            assert.ok(content.includes('listMessages'), 'must support listMessages');
            assert.ok(content.includes('sendMessage'), 'must support sendMessage');
            assert.ok(content.includes('_parseError'), 'must include error parsing helper');
        });

        test('ragChatService targets correct backend API routes without hardcoded URLs', () => {
            const content = fs.readFileSync(servicePath, 'utf8');
            assert.ok(content.includes("'rag/conversations/'"), 'targets rag/conversations/');
            assert.ok(content.includes("`rag/conversations/${conversationId}/messages/`"), 'targets rag/conversations/{id}/messages/');
            assert.ok(content.includes("`rag/conversations/${id}/archive/`"), 'targets rag/conversations/{id}/archive/');
            assert.ok(!content.includes('http://'), 'must not hardcode http backend URL in service methods');
            assert.ok(!content.includes('https://'), 'must not hardcode https backend URL in service methods');
        });

        test('ragChatService error parser correctly maps 401, 404, 429, 502, 503, 504 HTTP codes', () => {
            const content = fs.readFileSync(servicePath, 'utf8');
            assert.ok(content.includes('status === 401'), 'handles 401 unauthorized');
            assert.ok(content.includes('status === 404'), 'handles 404 not found');
            assert.ok(content.includes('status === 429'), 'handles 429 rate limit exceeded');
            assert.ok(content.includes('status === 504'), 'handles 504 gateway timeout');
            assert.ok(content.includes('status === 503'), 'handles 503 service unavailable');
            assert.ok(content.includes('status === 502'), 'handles 502 bad gateway');
            assert.ok(!content.includes('localStorage.setItem("gemini_key"'), 'never exposes or stores gemini API key');
        });
    });

    describe('2. Component Contracts & Implementation', () => {
        const compDir = path.join(SRC_DIR, 'components', 'ai-assistant');

        test('All required AI Assistant components exist', () => {
            const requiredFiles = [
                'SourceCitations.jsx',
                'TypingIndicator.jsx',
                'EmptyChatState.jsx',
                'DeleteConversationDialog.jsx',
                'ChatMessage.jsx',
                'ChatMessageList.jsx',
                'ChatInput.jsx',
                'ChatHeader.jsx',
                'ChatSidebar.jsx'
            ];

            for (const file of requiredFiles) {
                const filePath = path.join(compDir, file);
                assert.ok(fs.existsSync(filePath), `Component ${file} must exist in components/ai-assistant/`);
            }
        });

        test('SourceCitations handles empty sources and formats title, page number, and marker', () => {
            const content = fs.readFileSync(path.join(compDir, 'SourceCitations.jsx'), 'utf8');
            assert.ok(content.includes('if (!sources || sources.length === 0)'), 'returns null when no sources exist');
            assert.ok(content.includes('src.document_title'), 'displays document title');
            assert.ok(content.includes('Page ${src.page_number}'), 'displays page number');
            assert.ok(content.includes('src.source_id'), 'displays source marker like [S1]');
            assert.ok(!content.includes('http://'), 'never exposes private http links');
            assert.ok(!content.includes('file:///'), 'never exposes file paths');
        });

        test('ChatMessage renders grounding badges and insufficient-context notices', () => {
            const content = fs.readFileSync(path.join(compDir, 'ChatMessage.jsx'), 'utf8');
            assert.ok(content.includes('Verified with GateVault Knowledge'), 'contains verified knowledge badge');
            assert.ok(content.includes('insufficient_context'), 'handles insufficient_context property');
            assert.ok(content.includes('SourceCitations'), 'renders SourceCitations subcomponent');
            assert.ok(content.includes('navigator.clipboard.writeText'), 'provides copy answer functionality');
            assert.ok(content.includes('whiteSpace: \'pre-wrap\''), 'preserves formatting and line breaks');
        });

        test('ChatInput enforces character limits, Enter to send, and Shift+Enter newline', () => {
            const content = fs.readFileSync(path.join(compDir, 'ChatInput.jsx'), 'utf8');
            assert.ok(content.includes('maxLength = 1000'), 'enforces 1000 character limit');
            assert.ok(content.includes("e.key === 'Enter' && !e.shiftKey"), 'handles Enter to send');
            assert.ok(content.includes('isArchived'), 'disables input and shows banner when archived');
            assert.ok(content.includes('charCount'), 'displays live character count');
        });

        test('EmptyChatState provides role-tailored prompt suggestions', () => {
            const content = fs.readFileSync(path.join(compDir, 'EmptyChatState.jsx'), 'utf8');
            assert.ok(content.includes('RESIDENT:'), 'provides resident prompts');
            assert.ok(content.includes('GUARD:'), 'provides guard prompts');
            assert.ok(content.includes('ADMIN:'), 'provides admin prompts');
            assert.ok(content.includes('onSelectPrompt'), 'invokes callback when suggestion is clicked');
        });

        test('DeleteConversationDialog requires confirmation before permanent deletion', () => {
            const content = fs.readFileSync(path.join(compDir, 'DeleteConversationDialog.jsx'), 'utf8');
            assert.ok(content.includes('Delete Conversation?'), 'displays confirmation title');
            assert.ok(content.includes('onConfirm'), 'has confirm callback');
            assert.ok(content.includes('onCancel'), 'has cancel callback');
            assert.ok(content.includes('deleting'), 'supports loading state during deletion');
        });

        test('ChatSidebar supports active/archived filters and mobile responsiveness', () => {
            const content = fs.readFileSync(path.join(compDir, 'ChatSidebar.jsx'), 'utf8');
            assert.ok(content.includes('filterStatus'), 'supports status filtering');
            assert.ok(content.includes('onNewChat'), 'triggers new chat creation');
            assert.ok(content.includes('isOpenMobile'), 'handles mobile drawer state');
            assert.ok(content.includes('onCloseMobile'), 'handles closing mobile drawer');
            assert.ok(content.includes('messages_count'), 'displays message count badge');
        });
    });

    describe('3. Page Layer & Route Integration (AIAssistant.jsx & App.jsx)', () => {
        test('AIAssistant page component exists and coordinates all subcomponents', () => {
            const pagePath = path.join(SRC_DIR, 'pages', 'AIAssistant.jsx');
            assert.ok(fs.existsSync(pagePath), 'AIAssistant.jsx must exist in pages/');
            const content = fs.readFileSync(pagePath, 'utf8');

            assert.ok(content.includes('ragChatService'), 'uses ragChatService');
            assert.ok(content.includes('ChatSidebar'), 'renders ChatSidebar');
            assert.ok(content.includes('ChatHeader'), 'renders ChatHeader');
            assert.ok(content.includes('ChatMessageList'), 'renders ChatMessageList');
            assert.ok(content.includes('ChatInput'), 'renders ChatInput');
            assert.ok(content.includes('handleSendMessage'), 'implements send message handler');
            assert.ok(content.includes('handleRetry'), 'implements retry on failure');
            assert.ok(content.includes('handleArchiveConversation'), 'implements archive conversation');
            assert.ok(content.includes('confirmDelete'), 'implements delete conversation');
            assert.ok(content.includes('generatingAnswer'), 'tracks answer generation state');
        });

        test('App.jsx registers /ai-assistant protected route with RoleBasedRoute', () => {
            const appPath = path.join(SRC_DIR, 'App.jsx');
            const content = fs.readFileSync(appPath, 'utf8');

            assert.ok(content.includes("import AIAssistant from './pages/AIAssistant'"), 'imports AIAssistant');
            assert.ok(content.includes('path="/ai-assistant"'), 'registers /ai-assistant path');
            assert.ok(
                content.includes("allowedRoles={['ADMIN', 'GUARD', 'RESIDENT']}"),
                'allows ADMIN, GUARD, and RESIDENT roles'
            );
        });
    });

    describe('4. Navigation Integration across Dashboards & Sidebars', () => {
        test('Sidebar.jsx includes AI Assistant NavLink for ADMIN, GUARD, and RESIDENT', () => {
            const sidebarPath = path.join(SRC_DIR, 'components', 'ui', 'Sidebar.jsx');
            const content = fs.readFileSync(sidebarPath, 'utf8');

            const matches = content.match(/to="\/ai-assistant"/g);
            assert.ok(matches && matches.length >= 3, 'Sidebar must have /ai-assistant link for all 3 roles');
        });

        test('Topbar.jsx includes direct AI Assistant shortcut button', () => {
            const topbarPath = path.join(SRC_DIR, 'components', 'ui', 'Topbar.jsx');
            const content = fs.readFileSync(topbarPath, 'utf8');

            assert.ok(content.includes("navigate('/ai-assistant')"), 'Topbar must have navigate to /ai-assistant');
            assert.ok(content.includes('AI Assistant'), 'Topbar button must have label AI Assistant');
        });

        test('ResidentDashboard.jsx includes AI Assistant banner', () => {
            const dashPath = path.join(SRC_DIR, 'pages', 'resident', 'ResidentDashboard.jsx');
            const content = fs.readFileSync(dashPath, 'utf8');

            assert.ok(content.includes('to="/ai-assistant"'), 'ResidentDashboard links to /ai-assistant');
            assert.ok(content.includes('Ask AI Assistant'), 'ResidentDashboard has Ask AI Assistant button');
        });

        test('GuardDashboard.jsx includes AI Assistant header action button', () => {
            const dashPath = path.join(SRC_DIR, 'pages', 'guard', 'GuardDashboard.jsx');
            const content = fs.readFileSync(dashPath, 'utf8');

            assert.ok(content.includes("navigate('/ai-assistant')"), 'GuardDashboard navigates to /ai-assistant');
            assert.ok(content.includes('AI Assistant'), 'GuardDashboard has AI Assistant button');
        });

        test('AdminDashboard.jsx includes AI Assistant quick action button', () => {
            const dashPath = path.join(SRC_DIR, 'pages', 'admin', 'AdminDashboard.jsx');
            const content = fs.readFileSync(dashPath, 'utf8');

            assert.ok(content.includes('to="/ai-assistant"'), 'AdminDashboard links to /ai-assistant');
            assert.ok(content.includes('AI Assistant'), 'AdminDashboard has AI Assistant button');
        });
    });

    describe('5. Security, Token Handling, and Boundaries', () => {
        test('Frontend code contains no hardcoded Gemini API keys or server secrets', () => {
            const allFiles = [
                path.join(SRC_DIR, 'services', 'ragChatService.js'),
                path.join(SRC_DIR, 'pages', 'AIAssistant.jsx'),
                path.join(SRC_DIR, 'components', 'ai-assistant', 'SourceCitations.jsx'),
                path.join(SRC_DIR, 'components', 'ai-assistant', 'ChatMessage.jsx'),
                path.join(SRC_DIR, 'components', 'ai-assistant', 'ChatInput.jsx')
            ];

            for (const file of allFiles) {
                const text = fs.readFileSync(file, 'utf8');
                assert.ok(!text.includes('AIzaSy'), `File ${path.basename(file)} must not contain raw Google API keys`);
                assert.ok(!text.includes('sk-'), `File ${path.basename(file)} must not contain OpenAI keys`);
            }
        });

        test('Out-of-scope capabilities remain excluded', () => {
            const allAssistantFiles = fs.readdirSync(path.join(SRC_DIR, 'components', 'ai-assistant'))
                .map(f => fs.readFileSync(path.join(SRC_DIR, 'components', 'ai-assistant', f), 'utf8'))
                .join('\n');

            assert.ok(!allAssistantFiles.includes('SpeechRecognition'), 'Voice recognition must not be implemented');
            assert.ok(!allAssistantFiles.includes('speechSynthesis'), 'Text-to-speech must not be implemented');
            assert.ok(!allAssistantFiles.includes('WebSocket'), 'WebSockets must not be implemented in Chunk 5');
            assert.ok(!allAssistantFiles.includes('MediaRecorder'), 'Audio recording must not be implemented');
        });
    });
});
