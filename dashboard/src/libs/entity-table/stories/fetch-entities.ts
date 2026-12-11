import { FetchEntityReturn } from "../hooks";

interface Entity {
    id: number;
    name: string;
    createdAt: string;
}

const massDataEntities = [
    { id: 1, name: "Sample 1", createdAt: "2023-01-01" },
    { id: 2, name: "Sample 2", createdAt: "2024-02-05" },
    { id: 3, name: "Sample 3", createdAt: "2022-03-08" },
    { id: 4, name: "Sample 4", createdAt: "2024-04-11" },
    { id: 5, name: "Sample 5", createdAt: "2023-05-06" },
    { id: 6, name: "Sample 6", createdAt: "2025-06-08" },
    { id: 7, name: "Sample 7", createdAt: "2027-07-10" },
    { id: 8, name: "Sample 8", createdAt: "2025-08-09" },
    { id: 9, name: "Sample 9", createdAt: "2025-06-08" },
    { id: 10, name: "Sample 10", createdAt: "2027-07-10" },
    { id: 11, name: "Sample 11", createdAt: "2025-08-09" },
    { id: 12, name: "Sample 12", createdAt: "2025-08-09" },
    { id: 13, name: "Sample 13", createdAt: "2023-09-12" },
    { id: 14, name: "Sample 14", createdAt: "2024-10-23" },
    { id: 15, name: "Sample 15", createdAt: "2022-11-29" },
    { id: 16, name: "Sample 16", createdAt: "2023-12-17" },
    { id: 17, name: "Sample 17", createdAt: "2025-01-05" },
    { id: 18, name: "Sample 18", createdAt: "2026-02-14" },
    { id: 19, name: "Sample 19", createdAt: "2025-03-21" },
    { id: 20, name: "Sample 20", createdAt: "2026-04-13" },
    { id: 21, name: "Sample 21", createdAt: "2023-01-01" },
    { id: 22, name: "Sample 22", createdAt: "2024-02-05" },
    { id: 23, name: "Sample 23", createdAt: "2022-03-08" },
    { id: 24, name: "Sample 24", createdAt: "2024-04-11" },
    { id: 25, name: "Sample 25", createdAt: "2023-05-06" },
    { id: 26, name: "Sample 26", createdAt: "2025-06-08" },
    { id: 27, name: "Sample 27", createdAt: "2027-07-10" },
    { id: 28, name: "Sample 28", createdAt: "2025-08-09" },
    { id: 29, name: "Sample 29", createdAt: "2025-06-08" },
    { id: 30, name: "Sample 30", createdAt: "2027-07-10" },
    { id: 31, name: "Sample 31", createdAt: "2025-08-09" },
    { id: 32, name: "Sample 32", createdAt: "2025-08-09" },
    { id: 33, name: "Sample 33", createdAt: "2023-09-12" },
    { id: 34, name: "Sample 34", createdAt: "2024-10-23" },
    { id: 35, name: "Sample 35", createdAt: "2022-11-29" },
    { id: 36, name: "Sample 36", createdAt: "2023-12-17" },
    { id: 37, name: "Sample 37", createdAt: "2025-01-05" },
    { id: 38, name: "Sample 38", createdAt: "2026-02-14" },
    { id: 39, name: "Sample 39", createdAt: "2025-03-21" },
    { id: 40, name: "Sample 40", createdAt: "2026-04-13" },
];

export const fetchEntity = async ({ queryKey }: { queryKey: any }) => {
    const [, pageIndex, pageSize, search, ,] = queryKey;

    const filteredEntities = search
        ? massDataEntities.filter(entity =>
            entity.name.toLowerCase().includes(search.toLowerCase())
        )
        : massDataEntities;

    const startIndex = (pageIndex - 1) * pageSize;
    const endIndex = startIndex + pageSize;

    const paginatedEntities = filteredEntities.slice(startIndex, endIndex);

    return {
        entities: paginatedEntities,
        pageCount: Math.ceil(filteredEntities.length / pageSize),
    };
}

export const fetchEntityLoading = async (): FetchEntityReturn<Entity> => {
    return new Promise((resolve) => {
        setTimeout(() => {
            resolve({
                entities: [{ id: 40, name: "Sample 40", createdAt: "2026-04-13" }],
                pageCount: 1,
            });
        }, 24 * 60 * 60 * 1000);
    });
}
