import { Component, lazy, Suspense, useState } from "react";
import { Refine } from "@refinedev/core";
import { useNotificationProvider } from "@refinedev/antd";
import routerProvider from "@refinedev/react-router";
import { Alert, Button, ConfigProvider, Layout, Menu, Spin, theme, Typography } from "antd";
import {
  DashboardOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  HistoryOutlined,
  LinkOutlined,
  MonitorOutlined,
  RobotOutlined,
  SettingOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from "react-router";
import { dataProvider } from "./providers/dataProvider";

const OverviewPage = lazy(() => import("./pages/OverviewPage").then((m) => ({ default: m.OverviewPage })));
const AgentsPage = lazy(() => import("./pages/AgentsPage").then((m) => ({ default: m.AgentsPage })));
const TasksPage = lazy(() => import("./pages/TasksPage").then((m) => ({ default: m.TasksPage })));
const TaskDetailPage = lazy(() => import("./pages/TaskDetailPage").then((m) => ({ default: m.TaskDetailPage })));
const MonitoringPage = lazy(() => import("./pages/MonitoringPage").then((m) => ({ default: m.MonitoringPage })));
const ResearchPage = lazy(() => import("./pages/ResearchPage").then((m) => ({ default: m.ResearchPage })));
const ReportsPage = lazy(() => import("./pages/ReportsPage").then((m) => ({ default: m.ReportsPage })));
const ReportDetailPage = lazy(() => import("./pages/ReportDetailPage").then((m) => ({ default: m.ReportDetailPage })));
const SourcesPage = lazy(() => import("./pages/SourcesPage").then((m) => ({ default: m.SourcesPage })));
const MemoryPage = lazy(() => import("./pages/MemoryPage").then((m) => ({ default: m.MemoryPage })));
const ActivityLogsPage = lazy(() => import("./pages/ActivityLogsPage").then((m) => ({ default: m.ActivityLogsPage })));
const ModelsPage = lazy(() => import("./pages/ModelsPage").then((m) => ({ default: m.ModelsPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

const NAV_ITEMS = [
  { key: "/", icon: <DashboardOutlined />, label: "Overview" },
  { key: "/agents", icon: <RobotOutlined />, label: "Agents" },
  { key: "/tasks", icon: <UnorderedListOutlined />, label: "Tasks" },
  { key: "/monitoring", icon: <MonitorOutlined />, label: "Monitoring" },
  { key: "/research", icon: <ExperimentOutlined />, label: "Research" },
  { key: "/reports", icon: <FileTextOutlined />, label: "Reports" },
  { key: "/sources", icon: <LinkOutlined />, label: "Sources" },
  { key: "/memory", icon: <DatabaseOutlined />, label: "Memory" },
  { key: "/activity", icon: <HistoryOutlined />, label: "Activity Logs" },
  { key: "/models", icon: <ThunderboltOutlined />, label: "Models" },
  { key: "/settings", icon: <SettingOutlined />, label: "Settings" },
];

class PageErrorBoundary extends Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <Alert
          type="error"
          showIcon
          message="Page failed to render"
          description={this.state.error.message}
          action={
            <Button size="small" onClick={() => this.setState({ error: null })}>
              Retry
            </Button>
          }
        />
      );
    }
    return this.props.children;
  }
}

function DashboardShell({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  const activeKey =
    NAV_ITEMS.find((item) => item.key !== "/" && location.pathname.startsWith(item.key))?.key ??
    "/";

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        width={220}
        theme="dark"
        style={{ position: "sticky", top: 0, height: "100vh", left: 0 }}
      >
        <div
          style={{
            height: 56,
            display: "flex",
            alignItems: "center",
            justifyContent: collapsed ? "center" : "flex-start",
            padding: collapsed ? 0 : "0 18px",
            borderBottom: "1px solid rgba(255,255,255,0.1)",
          }}
        >
          <ExperimentOutlined style={{ fontSize: 20, color: "#60a5fa" }} />
          {!collapsed && (
            <Text strong style={{ color: "#ffffff", marginLeft: 10, fontSize: 15 }}>
              Researcher Agent
            </Text>
          )}
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[activeKey]}
          items={NAV_ITEMS}
          onClick={({ key }) => navigate(key)}
          style={{ marginTop: 8 }}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: "#ffffff",
            padding: "0 24px",
            borderBottom: "1px solid #e5e7eb",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <Text strong style={{ fontSize: 15 }}>
            Autonomous Research Control Center
          </Text>
          <Text type="secondary" style={{ fontSize: 12 }}>
            Local Loopback Mode &bull; 127.0.0.1
          </Text>
        </Header>
        <Content style={{ margin: 24, maxWidth: 1440, width: "calc(100% - 48px)", alignSelf: "center" }}>
          <PageErrorBoundary>
            <Suspense
              fallback={
                <div style={{ textAlign: "center", padding: 64 }}>
                  <Spin size="large" />
                </div>
              }
            >
              {children}
            </Suspense>
          </PageErrorBoundary>
        </Content>
      </Layout>
    </Layout>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <ConfigProvider
        theme={{
          algorithm: theme.defaultAlgorithm,
          token: {
            colorPrimary: "#1677ff",
            borderRadius: 6,
          },
        }}
      >
        <Refine
          dataProvider={dataProvider}
          notificationProvider={useNotificationProvider}
          routerProvider={routerProvider}
          options={{
            syncWithLocation: true,
            warnWhenUnsavedChanges: false,
            disableTelemetry: true,
          }}
          resources={[
            { name: "overview", list: "/", meta: { label: "Overview" } },
            { name: "agents", list: "/agents", meta: { label: "Agents" } },
            { name: "tasks", list: "/tasks", show: "/tasks/:id", meta: { label: "Tasks" } },
            { name: "monitoring", list: "/monitoring", meta: { label: "Monitoring" } },
            { name: "research", list: "/research", meta: { label: "Research" } },
            { name: "reports", list: "/reports", show: "/reports/:id", meta: { label: "Reports" } },
            { name: "sources", list: "/sources", meta: { label: "Sources" } },
            { name: "memory", list: "/memory", meta: { label: "Memory" } },
            { name: "activity", list: "/activity", meta: { label: "Activity Logs" } },
            { name: "models", list: "/models", meta: { label: "Models" } },
            { name: "settings", list: "/settings", meta: { label: "Settings" } },
          ]}
        >
          <DashboardShell>
            <Routes>
              <Route path="/" element={<OverviewPage />} />
              <Route path="/agents" element={<AgentsPage />} />
              <Route path="/tasks" element={<TasksPage />} />
              <Route path="/tasks/:id" element={<TaskDetailPage />} />
              <Route path="/monitoring" element={<MonitoringPage />} />
              <Route path="/research" element={<ResearchPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route path="/reports/:id" element={<ReportDetailPage />} />
              <Route path="/sources" element={<SourcesPage />} />
              <Route path="/memory" element={<MemoryPage />} />
              <Route path="/activity" element={<ActivityLogsPage />} />
              <Route path="/models" element={<ModelsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </DashboardShell>
        </Refine>
      </ConfigProvider>
    </BrowserRouter>
  );
}

export default App;
