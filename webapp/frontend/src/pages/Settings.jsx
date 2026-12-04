import React, { useEffect, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Center,
  CopyButton,
  Divider,
  Group,
  Loader,
  NumberInput,
  PasswordInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core';
import {
  IconAlertCircle,
  IconAlertTriangle,
  IconArrowLeft,
  IconBell,
  IconCheck,
  IconClock,
  IconCopy,
  IconCpu,
  IconDeviceFloppy,
  IconMessageCircle,
  IconPlayerPlay,
  IconRefresh,
  IconSend,
  IconServer,
  IconSettings,
  IconUser,
  IconWebhook,
} from '@tabler/icons-react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { notifications } from '@mantine/notifications';
import ReportScheduleSection from '../components/settings/ReportScheduleSection';
import { useAuth } from '../context/AuthContext';
import { useBubblePref } from '../hooks/useBubblePref';
import {
  getAdminSettings,
  getChatSystemStatus,
  getProjects,
  runModelBatch,
  testSlackBot,
  testSlackWebhook,
  updateAdminSettings,
} from '../api/client';
import '../styles/kaggleTokens.css';

function formatDateTime(isoString, fallback = 'Chưa có dữ liệu') {
  if (!isoString) return fallback;
  try {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return isoString;
    return date.toLocaleString('vi-VN', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  } catch {
    return isoString;
  }
}

function SettingsCard({ title, icon, children, right }) {
  return (
    <div className="erw-settings-card">
      <Group justify="space-between" align="center" mb="md" wrap="wrap">
        <Group gap="xs">
          {icon}
          <Text className="erw-settings-headline">{title}</Text>
        </Group>
        {right}
      </Group>
      {children}
    </div>
  );
}

function StatusBadge({ ok, labelOk, labelBad }) {
  return (
    <span className={ok ? 'erw-settings-badge' : 'erw-settings-badge-error'}>
      {ok ? labelOk : labelBad}
    </span>
  );
}

export default function Settings({
  onBackToDashboard,
  project = '',
  projects: projectsProp,
  onOpenChat,
  onOpenReports,
  onOpenUsers,
  onOpenProjectSettings,
}) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const isAdmin = Boolean(user?.is_admin);
  const [bubbleEnabled, setBubbleEnabled, bubbleMeta] = useBubblePref(Boolean(user));

  const {
    data: adminSettings,
    isLoading: isLoadingSettings,
    error: settingsError,
    refetch: refetchSettings,
  } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: getAdminSettings,
    enabled: isAdmin,
    staleTime: 10000,
  });

  const {
    data: projectsQuery = [],
    isLoading: isLoadingProjects,
    refetch: refetchProjects,
  } = useQuery({
    queryKey: ['projects'],
    queryFn: getProjects,
    enabled: Boolean(user),
    staleTime: 30000,
  });

  const projects = projectsProp ?? projectsQuery;
  const isPmSomewhere = isAdmin || projects.some((item) => item.role === 'pm');
  const canChatSettings = isPmSomewhere;

  const systemStatus = useQuery({
    queryKey: ['chat-system-status'],
    queryFn: getChatSystemStatus,
    enabled: canChatSettings,
    staleTime: 30000,
  });

  const [delayThreshold, setDelayThreshold] = useState(0.55);
  const [criticalityTopPct, setCriticalityTopPct] = useState(0.05);
  const [llmModel, setLlmModel] = useState('gemma4:e4b');
  const [slackWebhookUrl, setSlackWebhookUrl] = useState('');
  const [slackMaxPerHourInput, setSlackMaxPerHourInput] = useState(20);
  const [webBaseUrl, setWebBaseUrl] = useState(
    typeof window !== 'undefined' ? window.location.origin : ''
  );
  const [slackBotToken, setSlackBotToken] = useState('');
  const [slackSigningSecret, setSlackSigningSecret] = useState('');
  const [slackDefaultProject, setSlackDefaultProject] = useState('');
  const [slackChannelProjects, setSlackChannelProjects] = useState('');
  const [slackDefaultUserEmail, setSlackDefaultUserEmail] = useState('');
  const [isRunningBatch, setIsRunningBatch] = useState(false);
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [isSavingSlack, setIsSavingSlack] = useState(false);
  const [isTestingSlack, setIsTestingSlack] = useState(false);
  const [isSavingSlackBot, setIsSavingSlackBot] = useState(false);
  const [isTestingSlackBot, setIsTestingSlackBot] = useState(false);

  useEffect(() => {
    if (!adminSettings) return;
    if (adminSettings.delay_threshold !== undefined && adminSettings.delay_threshold !== null) {
      setDelayThreshold(Number(adminSettings.delay_threshold));
    }
    if (adminSettings.criticality_top_pct !== undefined && adminSettings.criticality_top_pct !== null) {
      setCriticalityTopPct(Number(adminSettings.criticality_top_pct));
    }
    if (adminSettings.llm_model) setLlmModel(String(adminSettings.llm_model));
    if (adminSettings.slack_webhook_url !== undefined && adminSettings.slack_webhook_url !== null) {
      setSlackWebhookUrl(String(adminSettings.slack_webhook_url));
    }
    if (adminSettings.slack_max_per_hour !== undefined && adminSettings.slack_max_per_hour !== null) {
      setSlackMaxPerHourInput(Number(adminSettings.slack_max_per_hour));
    }
    if (adminSettings.web_base_url) {
      setWebBaseUrl(String(adminSettings.web_base_url));
    }
    if (adminSettings.slack_bot_token !== undefined && adminSettings.slack_bot_token !== null) {
      setSlackBotToken(String(adminSettings.slack_bot_token));
    }
    if (adminSettings.slack_signing_secret !== undefined && adminSettings.slack_signing_secret !== null) {
      setSlackSigningSecret(String(adminSettings.slack_signing_secret));
    }
    if (adminSettings.slack_default_project !== undefined && adminSettings.slack_default_project !== null) {
      setSlackDefaultProject(String(adminSettings.slack_default_project));
    }
    if (adminSettings.slack_channel_projects !== undefined && adminSettings.slack_channel_projects !== null) {
      setSlackChannelProjects(String(adminSettings.slack_channel_projects));
    }
    if (adminSettings.slack_default_user_email !== undefined && adminSettings.slack_default_user_email !== null) {
      setSlackDefaultUserEmail(String(adminSettings.slack_default_user_email));
    }
  }, [adminSettings]);

  const handleRunBatch = async () => {
    setIsRunningBatch(true);
    try {
      const res = await runModelBatch();
      notifications.show({
        title: 'Kích hoạt thành công',
        message: res?.message || 'Đã kích hoạt chạy lô mô hình trong tiến trình nền!',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['admin-settings'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-board'] }),
      ]);
    } catch (err) {
      if (err.status === 409) {
        notifications.show({
          title: 'Hệ thống đang chạy lô',
          message: 'Lô mô hình đang được chạy, vui lòng chờ hoàn tất!',
          color: 'yellow',
          icon: <IconAlertTriangle size={18} />,
        });
      } else {
        notifications.show({
          title: 'Kích hoạt thất bại',
          message: err.message || 'Không thể khởi chạy lô mô hình.',
          color: 'red',
          icon: <IconAlertCircle size={18} />,
        });
      }
    } finally {
      setIsRunningBatch(false);
    }
  };

  const handleSaveSettings = async (e) => {
    if (e?.preventDefault) e.preventDefault();
    setIsSavingSettings(true);
    try {
      await updateAdminSettings({
        delay_threshold: Number(delayThreshold),
        criticality_top_pct: Number(criticalityTopPct),
        llm_model: String(llmModel).trim(),
      });
      notifications.show({
        title: 'Lưu cấu hình thành công',
        message: 'Đã lưu cấu hình ngưỡng rủi ro và mô hình LLM.',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
      await queryClient.invalidateQueries({ queryKey: ['admin-settings'] });
    } catch (err) {
      notifications.show({
        title: 'Lưu cấu hình thất bại',
        message: err.message || 'Không thể lưu cấu hình quản trị.',
        color: 'red',
        icon: <IconAlertCircle size={18} />,
      });
    } finally {
      setIsSavingSettings(false);
    }
  };

  const handleSaveSlack = async (e) => {
    if (e?.preventDefault) e.preventDefault();
    setIsSavingSlack(true);
    try {
      await updateAdminSettings({
        slack_webhook_url: String(slackWebhookUrl).trim(),
        slack_max_per_hour: Number(slackMaxPerHourInput) || 20,
        web_base_url: String(webBaseUrl).trim(),
      });
      notifications.show({
        title: 'Đã lưu cấu hình Slack',
        message: String(slackWebhookUrl).trim()
          ? 'Đã cập nhật Slack Webhook URL và giới hạn gửi.'
          : 'Đã ngắt kết nối Slack Webhook.',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['admin-settings'] }),
        queryClient.invalidateQueries({ queryKey: ['chat-system-status'] }),
      ]);
    } catch (err) {
      notifications.show({
        title: 'Lưu cấu hình Slack thất bại',
        message: err.message || 'Không thể lưu cấu hình Slack.',
        color: 'red',
        icon: <IconAlertCircle size={18} />,
      });
    } finally {
      setIsSavingSlack(false);
    }
  };

  const handleTestSlack = async () => {
    setIsTestingSlack(true);
    try {
      const res = await testSlackWebhook(String(slackWebhookUrl).trim());
      notifications.show({
        title: 'Kết nối Slack thành công',
        message: res?.message || 'Đã gửi tin nhắn kiểm tra tới Slack.',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
    } catch (err) {
      notifications.show({
        title: 'Gửi thử Slack thất bại',
        message: err.message || 'Không thể gửi tin nhắn tới Slack Webhook.',
        color: 'red',
        icon: <IconAlertCircle size={18} />,
      });
    } finally {
      setIsTestingSlack(false);
    }
  };

  const handleSaveSlackBot = async (e) => {
    if (e?.preventDefault) e.preventDefault();
    setIsSavingSlackBot(true);
    try {
      await updateAdminSettings({
        slack_bot_token: String(slackBotToken).trim(),
        slack_signing_secret: String(slackSigningSecret).trim(),
        slack_default_project: String(slackDefaultProject || '').trim(),
        slack_channel_projects: String(slackChannelProjects).trim(),
        slack_default_user_email: String(slackDefaultUserEmail).trim(),
      });
      notifications.show({
        title: 'Đã lưu cấu hình Slack Bot',
        message:
          String(slackBotToken).trim() && String(slackSigningSecret).trim()
            ? 'Slack Bot đã sẵn sàng nhận tin nhắn từ Slack Events API.'
            : 'Đã lưu thay đổi cấu hình Slack Bot.',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['admin-settings'] }),
        queryClient.invalidateQueries({ queryKey: ['chat-system-status'] }),
      ]);
    } catch (err) {
      notifications.show({
        title: 'Lưu cấu hình Slack Bot thất bại',
        message: err.message || 'Không thể lưu cấu hình Slack Bot.',
        color: 'red',
        icon: <IconAlertCircle size={18} />,
      });
    } finally {
      setIsSavingSlackBot(false);
    }
  };

  const handleTestSlackBot = async () => {
    setIsTestingSlackBot(true);
    try {
      const res = await testSlackBot(String(slackBotToken).trim());
      notifications.show({
        title: 'Slack Bot hợp lệ',
        message: res?.message || 'Kết nối Slack Bot thành công.',
        color: 'teal',
        icon: <IconCheck size={18} />,
      });
    } catch (err) {
      notifications.show({
        title: 'Kiểm tra Slack Bot thất bại',
        message: err.message || 'Không thể xác thực Slack Bot Token.',
        color: 'red',
        icon: <IconAlertCircle size={18} />,
      });
    } finally {
      setIsTestingSlackBot(false);
    }
  };

  const handleRefreshAll = async () => {
    const jobs = [refetchProjects()];
    if (isAdmin) jobs.push(refetchSettings());
    if (canChatSettings) jobs.push(systemStatus.refetch());
    await Promise.all(jobs);
  };

  const status = systemStatus.data;
  const embedModel = status?.embed_model || 'nomic-embed-text';
  const chatModel = status?.llm_model || adminSettings?.llm_model || llmModel;
  const ollamaOk = status ? Boolean(status.ollama_reachable) : null;
  const ragOk = status ? Boolean(status.rag_index_present) : null;
  const slackConfigured = Boolean(status?.slack_webhook_configured);
  const slackBotConfigured = Boolean(status?.slack_bot_configured);
  const digestTime = status?.digest_time || '08:00';
  const slackMaxPerHour = status?.slack_max_per_hour;
  const statusTz = status?.tz;
  const slackEventsUrl =
    adminSettings?.slack_events_url ||
    `${(webBaseUrl || (typeof window !== 'undefined' ? window.location.origin : '')).replace(/\/$/, '')}/webhooks/slack/events`;
  const projectSelectOptions = projects.map((item) => ({
    value: item.key,
    label: item.name ? `${item.key} — ${item.name}` : item.key,
  }));

  return (
    <div className="erw-settings-scope">
      <Stack gap="xl" maw={1120} mx="auto">
        <Group justify="space-between" align="center" wrap="wrap">
          <Box>
            <Group gap="xs">
              <IconSettings size={28} stroke={1.5} color="var(--color-secondary)" />
              <Title order={2} className="erw-settings-page-title">
                Cài đặt
              </Title>
            </Group>
            <Text className="erw-settings-meta" mt={4}>
              Cấu hình lịch báo cáo, ghi nhớ, bề mặt chat, thông báo và (admin) hệ thống.
            </Text>
          </Box>
          <Group gap="sm">
            <Tooltip label="Làm mới" withArrow position="bottom">
              <ActionIcon
                variant="light"
                color="blue"
                size="lg"
                radius="md"
                onClick={handleRefreshAll}
                aria-label="Làm mới trang cài đặt"
              >
                <IconRefresh size={18} stroke={1.5} />
              </ActionIcon>
            </Tooltip>
            {onBackToDashboard && (
              <Button
                className="erw-settings-btn-secondary"
                leftSection={<IconArrowLeft size={16} />}
                onClick={onBackToDashboard}
              >
                Về Bảng
              </Button>
            )}
          </Group>
        </Group>

        <SettingsCard
          title="Vai trò của tôi"
          icon={<IconUser size={22} color="var(--color-secondary)" />}
          right={
            <Group gap="xs">
              {onOpenProjectSettings ? (
                <Button className="erw-settings-btn-secondary" size="compact-sm" onClick={onOpenProjectSettings}>
                  Cài đặt dự án
                </Button>
              ) : null}
              {isAdmin && onOpenUsers ? (
                <Button className="erw-settings-btn-secondary" size="compact-sm" onClick={onOpenUsers}>
                  Người dùng hệ thống
                </Button>
              ) : null}
            </Group>
          }
        >
          {isLoadingProjects ? (
            <Center py="md">
              <Loader size="sm" type="dots" />
            </Center>
          ) : projects.length === 0 ? (
            <Text className="erw-settings-meta">Chưa có dự án trong tài khoản.</Text>
          ) : (
            <>
              <Table.ScrollContainer minWidth={480}>
                <Table verticalSpacing="sm">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Mã</Table.Th>
                      <Table.Th>Tên</Table.Th>
                      <Table.Th>Nguồn</Table.Th>
                      <Table.Th>Vai trò</Table.Th>
                      <Table.Th>Theo dõi</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {projects.map((item) => (
                      <Table.Tr key={item.key}>
                        <Table.Td>
                          <Badge variant="light" color="blue" size="md">
                            {item.key}
                          </Badge>
                        </Table.Td>
                        <Table.Td>
                          <Text size="sm" fw={500}>
                            {item.name || '—'}
                          </Text>
                        </Table.Td>
                        <Table.Td>
                          <Badge color={item.origin === 'jira' ? 'orange' : 'violet'} size="sm" variant="light">
                            {item.origin === 'jira' ? 'Jira' : 'Simulate'}
                          </Badge>
                        </Table.Td>
                        <Table.Td>
                          <Text size="sm">{user.is_admin ? 'admin' : item.role || 'viewer'}</Text>
                        </Table.Td>
                        <Table.Td>
                          {item.tracked ? (
                            <Badge color="teal" size="sm" variant="light">
                              Tracked
                            </Badge>
                          ) : (
                            <Badge color="gray" size="sm" variant="light">
                              Off
                            </Badge>
                          )}
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
              <Text className="erw-settings-meta" mt="sm">
                Thành viên, ghi nhớ chat và theo dõi từng dự án nằm ở{' '}
                <strong>Cài đặt dự án</strong>
                {onOpenProjectSettings ? ' (nút phía trên).' : ' — chọn dự án trên Header trước.'}
              </Text>
            </>
          )}
        </SettingsCard>

        {canChatSettings && (
          <>
            <SettingsCard
              title="Lịch báo cáo chat"
              icon={<IconClock size={22} color="var(--color-secondary)" />}
            >
              <ReportScheduleSection onViewReports={onOpenReports || onOpenChat} />
            </SettingsCard>

            <SettingsCard
              title="Bề mặt chat"
              icon={<IconMessageCircle size={22} color="var(--color-secondary)" />}
            >
              <Stack gap="sm">
                <Switch
                  checked={bubbleEnabled}
                  onChange={(event) => setBubbleEnabled(event.currentTarget.checked)}
                  disabled={bubbleMeta.isLoading || bubbleMeta.isSaving}
                  label="Hiện bubble chat trên Bảng / Danh sách"
                  description="Tắt để chỉ dùng tab Chat (tab-only). Lưu qua /api/chat/prefs."
                  className="erw-settings-switch"
                />
                {bubbleMeta.error && (
                  <Text className="erw-settings-error">
                    {bubbleMeta.error.message || 'Không lưu được pref bubble.'}
                  </Text>
                )}
                <Text className="erw-settings-meta">
                  File báo cáo sức khỏe: nav Báo cáo hoặc Chat
                  {onOpenReports ? (
                    <>
                      {' — '}
                      <Button variant="subtle" size="compact-xs" className="erw-settings-link" onClick={onOpenReports}>
                        Mở Báo cáo
                      </Button>
                    </>
                  ) : onOpenChat ? (
                    <>
                      {' — '}
                      <Button variant="subtle" size="compact-xs" className="erw-settings-link" onClick={onOpenChat}>
                        Mở Chat
                      </Button>
                    </>
                  ) : null}
                  .
                </Text>
              </Stack>
            </SettingsCard>

            <SettingsCard
              title="Trạng thái LLM / Ollama / embed"
              icon={<IconCpu size={22} color="var(--color-secondary)" />}
            >
              <Stack gap="sm">
                {systemStatus.isError && (
                  <Text className="erw-settings-error">
                    {systemStatus.error?.message || 'Không tải được system-status.'}
                  </Text>
                )}
                <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Chat model</Text>
                    <Text className="erw-settings-body">{chatModel}</Text>
                  </div>
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Embed model</Text>
                    <Text className="erw-settings-body">{embedModel}</Text>
                  </div>
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Ollama</Text>
                    {systemStatus.isLoading || ollamaOk === null ? (
                      <Text className="erw-settings-meta">Đang kiểm tra…</Text>
                    ) : (
                      <StatusBadge ok={ollamaOk} labelOk="Reachable" labelBad="Offline" />
                    )}
                  </div>
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">RAG index</Text>
                    {systemStatus.isLoading || ragOk === null ? (
                      <Text className="erw-settings-meta">Đang kiểm tra…</Text>
                    ) : (
                      <StatusBadge ok={ragOk} labelOk="Present" labelBad="Missing" />
                    )}
                  </div>
                </SimpleGrid>
                {statusTz && <Text className="erw-settings-meta">Timezone máy chủ: {statusTz}</Text>}
                {!isAdmin && (
                  <Text className="erw-settings-meta">PM xem trạng thái read-only; admin đổi model ở mục Admin.</Text>
                )}
              </Stack>
            </SettingsCard>

            <SettingsCard
              title="Thông báo / Slack"
              icon={<IconBell size={22} color="var(--color-secondary)" />}
            >
              <Stack gap="sm">
                <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Slack webhook</Text>
                    <StatusBadge
                      ok={slackConfigured}
                      labelOk="Đã cấu hình"
                      labelBad="Chưa cấu hình"
                    />
                  </div>
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Slack Bot (Chat)</Text>
                    <StatusBadge
                      ok={slackBotConfigured}
                      labelOk="Đã cấu hình"
                      labelBad="Chưa cấu hình"
                    />
                  </div>
                  <div className="erw-settings-field">
                    <Text className="erw-settings-label">Digest time</Text>
                    <Text className="erw-settings-body">{digestTime}</Text>
                  </div>
                  {!isAdmin && slackMaxPerHour != null && (
                    <div className="erw-settings-field">
                      <Text className="erw-settings-label">Slack max / hour</Text>
                      <Text className="erw-settings-body">{slackMaxPerHour}</Text>
                    </div>
                  )}
                </SimpleGrid>

                {isAdmin && (
                  <>
                    <Divider my="xs" label="Cấu hình Slack (không cần .env)" labelPosition="left" />
                    <form onSubmit={handleSaveSlack}>
                      <Stack gap="md">
                        <PasswordInput
                          className="erw-settings-input"
                          label="Slack Incoming Webhook URL"
                          description="Tạo tại api.slack.com/apps → Incoming Webhooks. Để trống và lưu để ngắt kết nối."
                          placeholder="https://hooks.slack.com/services/..."
                          value={slackWebhookUrl}
                          onChange={(e) => setSlackWebhookUrl(e.currentTarget.value)}
                        />
                        <NumberInput
                          className="erw-settings-input"
                          label="Giới hạn tin nhắn Slack / giờ"
                          description="Mặc định: 20 (từ 1 đến 500)"
                          value={slackMaxPerHourInput}
                          onChange={(val) => setSlackMaxPerHourInput(val === '' ? 20 : Number(val))}
                          min={1}
                          max={500}
                          step={1}
                          required
                        />
                        <TextInput
                          className="erw-settings-input"
                          label="Public App Origin (URL mở từ Slack)"
                          description="Link 'Mở trên Early Risk' trong tin nhắn Slack sẽ trỏ tới domain này."
                          placeholder="https://your-domain.ngrok-free.app"
                          value={webBaseUrl}
                          onChange={(e) => setWebBaseUrl(e.currentTarget.value)}
                        />
                        <Group justify="flex-end" gap="sm">
                          <Button
                            type="button"
                            className="erw-settings-btn-secondary"
                            leftSection={<IconSend size={16} />}
                            loading={isTestingSlack}
                            disabled={!slackWebhookUrl.trim() || isSavingSlack}
                            onClick={handleTestSlack}
                          >
                            Gửi thử
                          </Button>
                          <Button
                            type="submit"
                            className="erw-settings-btn-primary"
                            leftSection={<IconDeviceFloppy size={18} />}
                            loading={isSavingSlack}
                          >
                            Lưu cấu hình Slack
                          </Button>
                        </Group>
                      </Stack>
                    </form>

                    <Divider my="sm" label="Slack Bot — Chat trực tiếp trên Slack (không cần .env)" labelPosition="left" />
                    <div className="erw-settings-field">
                      <Group justify="space-between" align="center" wrap="nowrap" gap="xs">
                        <Box style={{ minWidth: 0 }}>
                          <Text className="erw-settings-label">Event Subscriptions Request URL</Text>
                          <Text className="erw-settings-body" style={{ wordBreak: 'break-all' }}>
                            {slackEventsUrl}
                          </Text>
                          <Text className="erw-settings-meta" mt={2}>
                            Dán URL này vào Slack App → Event Subscriptions (bật sự kiện <code>app_mention</code> và <code>message.im</code>).
                          </Text>
                        </Box>
                        <CopyButton value={slackEventsUrl}>
                          {({ copied, copy }) => (
                            <Button
                              type="button"
                              size="xs"
                              variant="light"
                              color={copied ? 'teal' : 'gray'}
                              leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                              onClick={copy}
                            >
                              {copied ? 'Đã chép' : 'Sao chép'}
                            </Button>
                          )}
                        </CopyButton>
                      </Group>
                    </div>
                    <form onSubmit={handleSaveSlackBot}>
                      <Stack gap="md">
                        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                          <PasswordInput
                            className="erw-settings-input"
                            label="Slack Bot Token (xoxb-...)"
                            description="Lấy tại OAuth & Permissions → Bot User OAuth Token."
                            placeholder="xoxb-..."
                            value={slackBotToken}
                            onChange={(e) => setSlackBotToken(e.currentTarget.value)}
                          />
                          <PasswordInput
                            className="erw-settings-input"
                            label="Slack Signing Secret"
                            description="Lấy tại Basic Information → App Credentials."
                            placeholder="Signing Secret"
                            value={slackSigningSecret}
                            onChange={(e) => setSlackSigningSecret(e.currentTarget.value)}
                          />
                        </SimpleGrid>
                        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                          <Select
                            className="erw-settings-input"
                            label="Dự án mặc định"
                            description="Dùng khi câu hỏi không ghi [PROJECT] và channel chưa map."
                            placeholder="Tự chọn dự án tracked đầu tiên"
                            data={projectSelectOptions}
                            value={slackDefaultProject || null}
                            onChange={(val) => setSlackDefaultProject(val || '')}
                            clearable
                            searchable
                          />
                          <TextInput
                            className="erw-settings-input"
                            label="Email tài khoản ERW dự phòng"
                            description="Tự map email Slack → ERW; dùng email này nếu không khớp."
                            placeholder="admin@example.com"
                            value={slackDefaultUserEmail}
                            onChange={(e) => setSlackDefaultUserEmail(e.currentTarget.value)}
                          />
                        </SimpleGrid>
                        <TextInput
                          className="erw-settings-input"
                          label="Mapping Channel ID → Dự án"
                          description="Gắn cố định mỗi Slack channel với một dự án (ví dụ: C01234567:DEMO, C07654321:OPS)."
                          placeholder="C01234567:DEMO, C07654321:OPS"
                          value={slackChannelProjects}
                          onChange={(e) => setSlackChannelProjects(e.currentTarget.value)}
                        />
                        <Group justify="flex-end" gap="sm">
                          <Button
                            type="button"
                            className="erw-settings-btn-secondary"
                            leftSection={<IconCheck size={16} />}
                            loading={isTestingSlackBot}
                            disabled={!slackBotToken.trim() || isSavingSlackBot}
                            onClick={handleTestSlackBot}
                          >
                            Kiểm tra Bot
                          </Button>
                          <Button
                            type="submit"
                            className="erw-settings-btn-primary"
                            leftSection={<IconDeviceFloppy size={18} />}
                            loading={isSavingSlackBot}
                          >
                            Lưu cấu hình Slack Bot
                          </Button>
                        </Group>
                      </Stack>
                    </form>
                  </>
                )}

                <Text className="erw-settings-meta">
                  Báo cáo chat vẫn vào timeline theo lịch của bạn. Agent không gửi Slack từ hội thoại.
                </Text>
              </Stack>
            </SettingsCard>
          </>
        )}

        {!canChatSettings && (
          <Alert icon={<IconAlertCircle size={18} />} color="gray" variant="light" radius="md">
            Tài khoản viewer chỉ xem vai trò và Cài đặt dự án (thành viên read-only). Chat / lịch báo cáo dành
            cho PM hoặc Admin.
          </Alert>
        )}

        {isAdmin && (
          <>
            <Divider label="Admin hệ thống" labelPosition="center" />

            {settingsError && (
              <Alert icon={<IconAlertCircle size={18} />} title="Không thể tải cấu hình quản trị" color="red" variant="light">
                {settingsError.message || 'Lỗi khi tải thông tin cấu hình từ máy chủ.'}
              </Alert>
            )}

            <SettingsCard
              title="Trạng thái Kết nối & Webhook Jira"
              icon={<IconWebhook size={22} color="var(--color-secondary)" />}
              right={
                <Badge variant="dot" color={adminSettings?.last_webhook_at ? 'green' : 'blue'} size="lg">
                  {adminSettings?.last_webhook_at ? 'Kết nối trực tuyến' : 'Sẵn sàng'}
                </Badge>
              }
            >
              {isLoadingSettings ? (
                <Center py="xl">
                  <Loader size="md" type="dots" />
                </Center>
              ) : (
                <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                  <div className="erw-settings-field">
                    <Group gap="xs" mb={4}>
                      <IconServer size={16} stroke={1.5} color="gray" />
                      <Text className="erw-settings-label">Jira Base URL</Text>
                    </Group>
                    <Text className="erw-settings-body" style={{ wordBreak: 'break-all' }}>
                      {adminSettings?.jira_base_url || 'Chưa cấu hình'}
                    </Text>
                  </div>
                  <div className="erw-settings-field">
                    <Group gap="xs" mb={4}>
                      <IconWebhook size={16} stroke={1.5} color="gray" />
                      <Text className="erw-settings-label">Webhook URL</Text>
                    </Group>
                    <Text className="erw-settings-body" style={{ wordBreak: 'break-all' }}>
                      {adminSettings?.webhook_url || 'Chưa cấu hình'}
                    </Text>
                  </div>
                  <div className="erw-settings-field">
                    <Group gap="xs" mb={4}>
                      <IconClock size={16} stroke={1.5} color="gray" />
                      <Text className="erw-settings-label">Webhook gần nhất</Text>
                    </Group>
                    <Text className="erw-settings-body">
                      {formatDateTime(adminSettings?.last_webhook_at, 'Chưa nhận webhook nào')}
                    </Text>
                  </div>
                  <div className="erw-settings-field">
                    <Group gap="xs" mb={4}>
                      <IconRefresh size={16} stroke={1.5} color="gray" />
                      <Text className="erw-settings-label">Catch-up gần nhất</Text>
                    </Group>
                    <Text className="erw-settings-body">
                      {formatDateTime(adminSettings?.last_catch_up_at, 'Chưa thực hiện đồng bộ bù')}
                    </Text>
                  </div>
                </SimpleGrid>
              )}
            </SettingsCard>

            <SettingsCard
              title="Điều khiển mô hình & chạy lô"
              icon={<IconCpu size={22} color="var(--color-secondary)" />}
              right={
                adminSettings?.model_mode ? (
                  <Badge variant="light" color="violet">
                    Chế độ: {adminSettings.model_mode}
                  </Badge>
                ) : null
              }
            >
              <Text className="erw-settings-body" mb="md">
                Quét công việc tracked, tính p_delay / criticality, và tạo đề xuất LLM cho rủi ro cao.
              </Text>
              <div className="erw-settings-field" style={{ marginBottom: 24 }}>
                <Group justify="space-between" align="center" wrap="wrap">
                  <Box style={{ maxWidth: 600 }}>
                    <Text fw={600} size="sm">
                      Chạy lô phân tích rủi ro tức thì
                    </Text>
                    <Text className="erw-settings-meta" mt={2}>
                      Chạy nền; có thể mất 10–60 giây tùy số lượng công việc.
                    </Text>
                  </Box>
                  <Button
                    className="erw-settings-btn-primary"
                    leftSection={<IconPlayerPlay size={18} stroke={2} />}
                    loading={isRunningBatch}
                    onClick={handleRunBatch}
                  >
                    Chạy lô mô hình ngay
                  </Button>
                </Group>
              </div>

              <Divider my="md" label="Ngưỡng & tham số" labelPosition="left" />

              <form onSubmit={handleSaveSettings}>
                <Stack gap="md">
                  <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                    <NumberInput
                      className="erw-settings-input"
                      label="Ngưỡng trễ hạn (p_delay)"
                      description="Mặc định: 0.55"
                      value={delayThreshold}
                      onChange={(val) => setDelayThreshold(val === '' ? 0.55 : Number(val))}
                      min={0.01}
                      max={0.99}
                      step={0.01}
                      decimalScale={2}
                      fixedDecimalScale
                      required
                    />
                    <NumberInput
                      className="erw-settings-input"
                      label="Ngưỡng quan trọng (criticality_top_pct)"
                      description="Mặc định: 0.05"
                      value={criticalityTopPct}
                      onChange={(val) => setCriticalityTopPct(val === '' ? 0.05 : Number(val))}
                      min={0.01}
                      max={0.5}
                      step={0.01}
                      decimalScale={2}
                      fixedDecimalScale
                      required
                    />
                  </SimpleGrid>
                  <TextInput
                    className="erw-settings-input"
                    label="Model LLM"
                    description="Tên mô hình Ollama. Mặc định: gemma4:e4b"
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.currentTarget.value)}
                    placeholder="gemma4:e4b"
                    required
                  />
                  <Group justify="flex-end">
                    <Button
                      type="submit"
                      className="erw-settings-btn-primary"
                      leftSection={<IconDeviceFloppy size={18} />}
                      loading={isSavingSettings}
                    >
                      Lưu cấu hình
                    </Button>
                  </Group>
                </Stack>
              </form>
            </SettingsCard>

            <Alert icon={<IconAlertCircle size={18} />} color="gray" variant="light" radius="md">
              Bật/tắt theo dõi từng dự án ở <strong>Cài đặt dự án</strong>
              {onOpenProjectSettings ? (
                <>
                  {' — '}
                  <Button variant="subtle" size="compact-xs" className="erw-settings-link" onClick={onOpenProjectSettings}>
                    mở trang
                  </Button>
                </>
              ) : (
                ' (chọn dự án trên Header trước).'
              )}
            </Alert>
          </>
        )}
      </Stack>
    </div>
  );
}
