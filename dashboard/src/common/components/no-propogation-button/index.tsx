import { type PropsWithChildren } from "react";

export function NoPropogationButton({ children }: PropsWithChildren) {
    return (
        <div
            className="flex flex-row gap-2 items-center"
            onClick={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") event.stopPropagation();
            }}
        >
            {children}
        </div>
    );
}
