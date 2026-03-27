"use client"

import {
    Compass,
    FileText,
    FolderKanban,
    Moon,
    Settings,
    Sun,
    TelescopeIcon,
    Home,
    MessageCircleQuestion,
} from "lucide-react";

import {
    Sidebar,
    SidebarContent,
    SidebarFooter,
    SidebarGroup,
    SidebarGroupContent,
    SidebarMenu,
    SidebarMenuItem,
    SidebarMenuButton,
} from "@/components/ui/sidebar";
import { useEffect, useState } from "react";
import { fetchFromApi } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useIsDarkMode } from "@/hooks/useDarkMode";
import Link from "next/link";
import { Conversation, PaperItem, Project } from "@/lib/schema";
import { useIsMobile } from "@/hooks/use-mobile";
import { CollapsibleSidebarMenu } from "./CollapsibleSidebarMenu";

const items = [
    { title: "Home", url: "/", icon: Home },
    { title: "Library", url: "/papers", icon: FileText },
    { title: "Projects", url: "/projects", icon: FolderKanban },
    { title: "Ask", url: "/understand", icon: TelescopeIcon },
    { title: "Discover", url: "/discover", icon: Compass, isNew: true },
]

export function AppSidebar() {
    const [allPapers, setAllPapers] = useState<PaperItem[]>([]);
    const [projects, setProjects] = useState<Project[]>([]);
    const [everythingConversations, setEverythingConversations] = useState<Conversation[]>([]);
    const { darkMode, toggleDarkMode } = useIsDarkMode();

    useEffect(() => {
        const fetchData = async () => {
            try {
                const [papersResponse, conversationsResponse, projectsResponse] = await Promise.all([
                    fetchFromApi("/api/paper/active"),
                    fetchFromApi("/api/conversation/everything"),
                    fetchFromApi("/api/projects"),
                ]);

                if (papersResponse.papers) {
                    const sortedPapers = papersResponse.papers.sort((a: PaperItem, b: PaperItem) => {
                        return new Date(b.created_at || "").getTime() - new Date(a.created_at || "").getTime();
                    });
                    setAllPapers(sortedPapers);
                }
                setEverythingConversations(conversationsResponse || []);
                setProjects(projectsResponse || []);
            } catch (error) {
                console.error("Error fetching sidebar data:", error);
            }
        };
        fetchData();
    }, []);

    return (
        <Sidebar variant="floating">
            <SidebarContent>
                <SidebarGroup>
                    <SidebarGroupContent>
                        <SidebarMenu>
                            {items.map((item) => {
                                if (item.title === "Library") {
                                    return (
                                        <CollapsibleSidebarMenu
                                            key={item.title}
                                            title={item.title}
                                            icon={item.icon}
                                            url={item.url}
                                            items={allPapers}
                                            getItemUrl={(paper) => `/paper/${paper.id}`}
                                            viewAllUrl="/papers"
                                            viewAllText="View all papers"
                                            defaultOpen={true}
                                        />
                                    )
                                }
                                if (item.title === "Ask") {
                                    return (
                                        <CollapsibleSidebarMenu
                                            key={item.title}
                                            title={item.title}
                                            icon={item.icon}
                                            url={item.url}
                                            items={everythingConversations}
                                            getItemUrl={(convo) => `/understand?id=${convo.id}`}
                                            viewAllUrl="/understand/past"
                                            viewAllText="View all chats"
                                            defaultOpen={false}
                                        />
                                    )
                                }
                                if (item.title === "Projects") {
                                    return (
                                        <CollapsibleSidebarMenu
                                            key={item.title}
                                            title={item.title}
                                            icon={item.icon}
                                            url={item.url}
                                            items={projects}
                                            getItemUrl={(project) => `/projects/${project.id}`}
                                            getItemName={(project) => project.title}
                                            viewAllUrl="/projects"
                                            viewAllText="View all projects"
                                            defaultOpen={false}
                                            maxItems={3}
                                        />
                                    )
                                }
                                return (
                                    <SidebarMenuItem key={item.title}>
                                        <SidebarMenuButton asChild>
                                            <Link href={item.url}>
                                                <item.icon />
                                                <span>{item.title}</span>
                                                {item.isNew && (
                                                    <Badge className="ml-auto text-[10px] px-1.5 py-0 bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-900">
                                                        New
                                                    </Badge>
                                                )}
                                            </Link>
                                        </SidebarMenuButton>
                                    </SidebarMenuItem>
                                )
                            })}
                        </SidebarMenu>
                    </SidebarGroupContent>
                </SidebarGroup>
            </SidebarContent>
            <SidebarFooter>
                <SidebarMenu>
                    <SidebarMenuItem>
                        <SidebarMenuButton asChild>
                            <Link href="/settings">
                                <Settings size={16} />
                                <span>Settings</span>
                            </Link>
                        </SidebarMenuButton>
                    </SidebarMenuItem>
                    <SidebarMenuItem>
                        <SidebarMenuButton asChild>
                            <a href="https://github.com/khoj-ai/openpaper/issues" target="_blank" rel="noreferrer">
                                <MessageCircleQuestion size={16} />
                                <span>Feedback</span>
                            </a>
                        </SidebarMenuButton>
                    </SidebarMenuItem>
                    <SidebarMenuItem>
                        <Button onClick={toggleDarkMode} variant="ghost" className="w-full justify-start px-2">
                            {darkMode ? <Sun size={16} className="mr-2" /> : <Moon size={16} className="mr-2" />}
                            {darkMode ? 'Light Mode' : 'Dark Mode'}
                        </Button>
                    </SidebarMenuItem>
                </SidebarMenu>
            </SidebarFooter>
        </Sidebar>
    )
}
