// Desktop stub — no subscription limits, all features always available.

export type SubscriptionData = Record<string, unknown>

export function useSubscription() {
    return { subscription: null as SubscriptionData | null, loading: false, refetch: () => {} }
}

// Limit checks — always false (never at limit)
export const isStorageAtLimit = (_s: unknown) => false
export const isStorageNearLimit = (_s: unknown) => false
export const isPaperUploadAtLimit = (_s: unknown) => false
export const isPaperUploadNearLimit = (_s: unknown) => false
export const isChatCreditAtLimit = (_s: unknown) => false
export const isChatCreditNearLimit = (_s: unknown) => false
export const isAudioOverviewAtLimit = (_s: unknown) => false
export const isAudioOverviewNearLimit = (_s: unknown) => false
export const isDataTableAtLimit = (_s: unknown) => false
export const isDataTableNearLimit = (_s: unknown) => false
export const isDiscoverSearchAtLimit = (_s: unknown) => false
export const isDiscoverSearchNearLimit = (_s: unknown) => false
export const isProjectAtLimit = (_s: unknown) => false
export const isProjectNearLimit = (_s: unknown) => false

// Usage percentages — always 0
export const getStorageUsagePercentage = (_s: unknown) => 0
export const getPaperUploadPercentage = (_s: unknown) => 0
export const getChatCreditUsagePercentage = (_s: unknown) => 0
export const getAudioOverviewUsagePercentage = (_s: unknown) => 0
export const getProjectUsagePercentage = (_s: unknown) => 0
export const getDataTableUsagePercentage = (_s: unknown) => 0
export const getDiscoverSearchUsagePercentage = (_s: unknown) => 0

// Utilities
export const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
    return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export const nextMonday = (): Date => {
    const d = new Date()
    d.setDate(d.getDate() + ((1 + 7 - d.getDay()) % 7 || 7))
    return d
}
