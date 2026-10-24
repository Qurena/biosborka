const id = encodeURIComponent;
export const routes = {
  profiles: "/demo/profiles",
  login: "/auth/demo",
  logout: "/auth/logout",
  me: "/me",
  issues: (company: string) => `/companies/${id(company)}/issues`,
  issue: (issue: string) => `/issues/${id(issue)}`,
  retryIssue: (issue: string) => `/issues/${id(issue)}/retry`,
  messages: (chat: string) => `/chats/${id(chat)}/messages`,
  job: (job: string) => `/jobs/${id(job)}`,
  retryJob: (job: string) => `/jobs/${id(job)}/retry`,
  newsState: (company: string, news: string) =>
    `/companies/${id(company)}/news/${id(news)}/state`,
  promos: (company: string, placement: string, issue: string) =>
    `/promos?${new URLSearchParams({ company_id: company, placement, issue_id: issue })}`,
};
