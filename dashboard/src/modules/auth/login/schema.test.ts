import { zodResolver } from "@hookform/resolvers/zod";
import { expect, it } from "vitest";
import { LoginSchema } from "./schema";

it("returns field errors for invalid credentials without throwing", async () => {
    const resolve = zodResolver(LoginSchema);
    const { errors } = await resolve(
        { username: "", password: "" },
        undefined,
        { fields: {}, shouldUseNativeValidation: false },
    );
    expect(errors).toMatchObject({
        username: { message: "Username is required" },
        password: { message: "Password is required" },
    });
});
