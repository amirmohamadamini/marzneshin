import {
    GeneralSchema,
    GeneralProfileFields,
    generalProfileDefaultValue,
} from "./general";
import { FC } from "react";
import { z } from "zod";

export type ProfileConfig = [z.ZodTypeAny, FC, object];

export const generalProfile: ProfileConfig = [
    GeneralSchema,
    GeneralProfileFields,
    generalProfileDefaultValue,
];
